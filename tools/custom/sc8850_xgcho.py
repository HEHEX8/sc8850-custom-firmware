#!/usr/bin/env python3
"""XG の Chorus を MU1000 に合わせる (第 112 回、校正の表は local/definitions/xg_chorus_calib.json、作り方は local/analysis/xg_calib/cho_fit.py)。

純正の XG の Chorus の処理 (エフェクト 02 01、振り分けは 0x21d800):
  種類 (20 / 21): 0x21e2b6 が表 0x201ac4 (MSB, LSB, GS の Macro, ?) を引き、GS の Macro の既定 (0x9490) を入れて反映 (0x26f570)。
    14 種類が GS の Chorus1 / Chorus3 / Flanger のどれかになるだけで、Level も Macro の既定の 64 に戻る (先に送った Return が消える)
  Return (2C): 0x21e3a6 が値をそのまま +0x2c (GS の Level) へ
  P1〜P4 (22〜25): 純正は捨てる。橋渡し (sc8850_xgbridge.py) が値をそのまま GS の Rate / Depth / Feedback / Delay へ写していた (単位が違う)
構造体 (0x9478 が返す): +0x2a Macro、+0x2b Pre-LPF、+0x2c Level、+0x2d Feedback、+0x2e Delay、+0x2f Rate、+0x30 Depth。
直すこと:
  1. 種類を選んだとき (0x21e374 の 9 命令を stub への跳びに): 純正の処理のあと、種類ごとの Pre-LPF / Feedback / Delay / Rate / Depth を
     GS の DT1 で出し (橋渡しの dt1_1)、系統と大きさの倍率を覚え、Level = Return x 倍率 / 64 を出す
  2. Return (0x21e3a6 を stub への跳びに): 生の値を覚えて Level = Return x 倍率 / 64
  3. P1〜P4: 橋渡しの表引きの換算 (LUT_RATE〜LUT_DELAY、系統ごとの 128 の表 x 4)
  4. XG On のあと: CHORUS1 の値を入れる (MU1000 の XG On は CHORUS1、8850 は GS の Chorus3 のままだった)

    local/venv/bin/python tools/custom/sc8850_xgcho.py      (progpatch の行)
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_xgbridge as XB  # noqa: E402

BASE = 0x200000
CALIB = os.path.join(paths.ROOT, 'local', 'definitions', 'xg_chorus_calib.json')
# 0x2e0000 から先は本体が設定を保存する所 (Initialize や設定の保存で消される、エミュの工場出荷の初期化で見つけた 2026-10-22)。使わない
ORG = 0x2df400                           # 空きフラッシュ (sendlend 0x2dec00〜0x2df400 の後ろ、0x2e0000 の手前)
TYPES_TAB = 0x2df500                     # 14 種 x 8: 系統, Pre-LPF, Feedback, Delay, Rate, Depth, 倍率, 0
LUT = XB.CHO_LUT                         # 4 x 4 系統 x 128 (0x2df600〜0x2dfe00)
LIMIT = 0x2dfe00
NFAM = XB.CHO_NFAM
TYPE_AT, TYPE_OLD, TYPE_BACK = 0x21e374, bytes.fromhex('d3268442430b6403d325e12a31dc430b2100'), 0x21e386
RET_AT, RET_OLD = 0x21e3a6, bytes.fromhex('4f22d3207ffc430b2f40')
GETCHO, APPLY, MACRO_LPF = 0x9478, 0x26f570, 0x26f5d4
XG_CAA, NEXT_OK = 0x1052caa, 0x20d9f6
RAM = XB.CHO_RAM                         # +0 倍率、+1 Return、+2 系統
ORDER = ['CHORUS1', 'CHORUS2', 'CHORUS3', 'CHORUS4', 'CELESTE1', 'CELESTE2', 'CELESTE3', 'CELESTE4', 'FLANGER1', 'FLANGER2', 'FLANGER3',
         'SYMPHONIC', 'PHASER1', 'ENS DETUNE']      # 表 0x201ac4 の並び

SRC = '''
; ===== XG On の GS リセットのあと (橋渡しの XGON_POST): CHORUS1 (種類 0) の値を入れる =====
xgon_post:  sts.l   pr,@-r15
            mov     #0,r4
            bsr     settype
            nop
            lds.l   @r15+,pr
            mov.l   #XGON_NEXT,r0           ; 続き (Variation の改造の XG On、無ければ戻るだけ)
            jmp     @r0
            nop
xgon_rts:   rts
            nop
; ===== 種類を選んだとき (0x21e374 から jmp): r4 = 表の項目、r5 = 構造体 + 43、r12 = 種類 x 4、r13 = 構造体 =====
type_stub:  mov.b   @(2,r4),r0
            mov.l   #MACRO_LPF,r3
            jsr     @r3
            mov     r0,r4
            mov     r13,r1
            add     #42,r1
            mov.l   #APPLY,r3
            jsr     @r3                     ; 純正の Macro の反映
            mov.b   r0,@r1
            mov     r12,r4
            bsr     settype
            shlr2   r4
            mov.l   #TYPE_BACK,r0
            jmp     @r0
            nop
; ===== settype: r4 = 種類の番号。系統と倍率を覚え、GS の DT1 で Pre-LPF / Feedback / Delay / Rate / Depth / Level を出す =====
settype:    sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   #TYPES_TAB,r8
            shll2   r4
            shll    r4
            add     r4,r8                   ; r8 = 項目
            mov.l   #RAM,r1
            mov.b   @r8,r0
            mov.b   r0,@(2,r1)              ; 系統
            mov.b   @(6,r8),r0
            mov.b   r0,@r1                  ; 倍率
            mov.b   @(1,r8),r0
            bsr     post
            mov     #0x39,r6                ; Pre-LPF
            mov.b   @(2,r8),r0
            bsr     post
            mov     #0x3b,r6                ; Feedback
            mov.b   @(3,r8),r0
            bsr     post
            mov     #0x3c,r6                ; Delay
            mov.b   @(4,r8),r0
            bsr     post
            mov     #0x3d,r6                ; Rate
            mov.b   @(5,r8),r0
            bsr     post
            mov     #0x3e,r6                ; Depth
            bsr     level
            nop
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
; ===== level: Level = Return x 倍率 / 64 (127 で頭打ち) を DT1 で =====
level:      mov.l   #RAM,r1
            mov.b   @r1,r0
            extu.b  r0,r2
            mov.b   @(1,r1),r0
            extu.b  r0,r0
            mulu.w  r0,r2
            sts     macl,r0
            shlr2   r0
            shlr2   r0
            shlr2   r0
            mov     #127,r1
            cmp/hi  r1,r0
            bf      lv_ok
            mov     r1,r0
lv_ok:      mov     #0x3a,r6
; ===== post: r0 = 値、r6 = GS の 40 01 の下位 =====
post:       extu.b  r0,r7
            mov     #0x40,r4
            mov.l   #DT1,r3
            jmp     @r3
            mov     #1,r5
; ===== Return (02 01 2C): 0x21e3a6 の代わり。r4 = 値 =====
ret_stub:   sts.l   pr,@-r15
            mov.l   #RAM,r1
            mov     r4,r0
            mov.b   r0,@(1,r1)              ; Return の生の値
            bsr     level
            nop
            mov.l   #XG_CAA,r4              ; 純正の続き: 番地を進めて「受けた」を返す
            mov.w   @r4,r2
            add     #1,r2
            mov.w   r2,@r4
            mov.l   #NEXT_OK,r0
            lds.l   @r15+,pr
            rts
            nop
            .pool
'''


def _sub(src, names):
    for k, v in sorted(names.items(), key=lambda kv: -len(kv[0])):
        src = src.replace('#' + k, '#%d' % v)
    return src


def calib():
    c = json.load(open(CALIB))
    types = [c['types'][n] for n in ORDER]
    tab = b''.join(bytes([t['fam'], t['lpf'], t['fb'], t['delay'], t['rate'], t['depth'], t['scale'], 0]) for t in types)
    lut = b''.join(bytes(c['lut'][k][f]) for k in ('rate', 'depth', 'fb', 'delay') for f in range(NFAM))
    assert len(lut) == 4 * NFAM * 128
    return tab, lut


XGON_NEXT = None                         # XG On のあとに続けて呼ぶもの (sc8850_xgvar.py)。None は戻るだけ


def names():
    _, labels = XB.build()
    return dict(XGON_NEXT=XGON_NEXT if XGON_NEXT is not None else 0,MACRO_LPF=MACRO_LPF, APPLY=APPLY, TYPE_BACK=TYPE_BACK, TYPES_TAB=TYPES_TAB, RAM=RAM, DT1=labels['dt1_1'], XG_CAA=XG_CAA,
                NEXT_OK=NEXT_OK)


def build():
    src = SRC if XGON_NEXT is not None else SRC.replace('#XGON_NEXT', '#xgon_rts')
    n = names()
    if XGON_NEXT is None:
        del n['XGON_NEXT']
    code, labels = SA.assemble(ORG, _sub(src, n))
    assert ORG + len(code) <= TYPES_TAB, hex(ORG + len(code))
    return code, labels


def enable():
    """橋渡しを Chorus の校正の形にする (sc8850_mods.py が XB.image_patches の前に呼ぶ)"""
    XB.CHO_CALIB = True
    XB.XGON_POST = ORG                  # xgon_post は先頭


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, labels = build()
    assert labels['xgon_post'] == ORG
    tab, lut = calib()
    assert rd(TYPE_AT, len(TYPE_OLD)) == TYPE_OLD, rd(TYPE_AT, len(TYPE_OLD)).hex()
    assert rd(RET_AT, len(RET_OLD)) == RET_OLD, rd(RET_AT, len(RET_OLD)).hex()
    assert all(b == 0xff for b in rd(ORG, LIMIT - ORG))
    # 0x21e374: mov.l @(0x21e380),r0 ; jmp @r0 ; nop ; nop x 3 ; .long type_stub (0x21e380) ; nop
    jump = bytes.fromhex('d002402b0009') + b'\x00\x09' * 3 + labels['type_stub'].to_bytes(4, 'big') + b'\x00\x09'
    assert len(jump) == len(TYPE_OLD)
    # 0x21e3a6: mov.l @(0x21e3ac),r0 ; jmp @r0 ; nop ; .long ret_stub
    rjump = bytes.fromhex('d001402b0009') + labels['ret_stub'].to_bytes(4, 'big')
    assert len(rjump) == len(RET_OLD)
    return [(ORG - BASE, code), (TYPES_TAB - BASE, tab), (LUT - BASE, lut), (TYPE_AT - BASE, jump), (RET_AT - BASE, rjump)]


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
