#!/usr/bin/env python3
"""XG の Reverb を MU1000 に合わせる (第 111 回、校正の表は local/definitions/xg_reverb_calib.json、作り方は local/analysis/xg_calib/rev_fit.py)。

純正の XG の Reverb の処理 (エフェクト 02 01):
  種類 (00 / 01): 表 0x201a90 (4 バイト: MSB, LSB, GS の Character, GS の Time、12 種) を引き、構造体 (0x9478 が返す) の +0x22 に Character、
    +0x26 に Time を書いて 0x26f57a で反映 (0x21e0d8〜0x21e14c)
  Reverb Time (02、P1): 0x21e198 が Character で 2 本の折れ線を使い分けて Time を作り、+0x26 へ (0x21e258)
  Return (0C): 0x21e282 (中継の pool 語 0x21e2fc から呼ばれる) が値をそのまま +0x25 (GS の Level) へ
直すこと:
  1. 表 0x201a90 の Character / Time を、MU1000 の既定の RT60 と大きさに合うものに (rev_fit.py が選ぶ)
  2. P1: 0x21e1b4〜 を表引き (Character x P1 → Time、MU1000 の P1 → RT60 と 8850 の Time → RT60 から)
  3. 大きさ: 種類ごとの倍率 SCALE (MU1000 との差の dB から) を種類を選ぶときに覚え、Level = Return x 倍率 / 64 (127 で頭打ち)。
     種類を選ぶとき (0x21e142 の 6 命令を stub への跳び先に) と、Return のとき (0x21e2fc を stub に) の両方で書き直す。
     倍率と Return の生の値は橋渡しの RAM (STATE +16 / +17、XG System On で 64、tools/custom/sc8850_xgbridge.py)

    local/venv/bin/python tools/custom/sc8850_xgrev.py      (progpatch の行)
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
CALIB = os.path.join(paths.ROOT, 'local', 'definitions', 'xg_reverb_calib.json')
TYPE_TABLE = 0x201a90
P1_AT, P1_END, P1_STORE = 0x21e1b4, 0x21e254, 0x21e258       # 0x21e258: mov #38,r0 ; mov.b r4,@(r0,r5) ; 反映。
# 0x21e254 は 0x21e1a0 が読む pool 語 (= 0x9478) なので触らない (第 111 回: ここまで nop で埋めて、P1 を受けると 0x90008 へ跳んで固まった)
TYPE_AT, TYPE_BACK = 0x21e142, 0x21e14e
TYPE_OLD = bytes.fromhex('e226d31232dc84c3430b2200')
RET_POOL, RET_OLD, RET_BACK = 0x21e2fc, 0x21e282, 0x21e298
GETREV, APPLY = 0x9478, 0x26f57a
RAMV = XB.STATE + 16                    # +0 倍率、+1 Return の生の値
STUB = 0x2dba00                         # 番地の下位バイトが 0 (0x21e142 の 6 命令で mov / shll8 / or だけで組める)
P1_TABLE = 0x2dbb00                     # 6 Character x 70
SCALE_TABLE = P1_TABLE + 6 * 70         # 12 種
LIMIT = 0x2dc000                        # usbflash の手前

STUB_SRC = '''
; ===== 種類を選ぶとき (0x21e142 から jmp): r11 = 種類 x 4、r12 = 表の項目、r13 = 構造体 =====
type_stub:  mov     r13,r2
            add     #38,r2
            mov.b   @(3,r12),r0
            mov.l   #APPLY,r3
            jsr     @r3                     ; 元の Time の書き込みと反映
            mov.b   r0,@r2
            mov     r11,r0
            shlr2   r0
            mov.l   #SCALE_TABLE,r1
            mov.b   @(r0,r1),r0
            mov.l   #RAMV,r1
            mov.b   r0,@r1                  ; この種類の倍率
            bsr     setlvl
            mov     r13,r5
            mov.l   #TYPE_BACK,r0
            jmp     @r0
            nop
; ===== Return (02 01 0C): 0x21e282 の代わり。r4 = 値 =====
ret_stub:   sts.l   pr,@-r15
            mov.l   #GETREV,r3
            add     #-4,r15
            jsr     @r3
            mov.b   r4,@r15
            mov     r0,r5                   ; 構造体
            mov.b   @r15,r0
            mov.l   #RAMV,r1
            mov.b   r0,@(1,r1)              ; Return の生の値
            bsr     setlvl
            nop
            mov.l   #RET_BACK,r0            ; 元の処理の続き (次の番地の中継、同じスタック)
            jmp     @r0
            nop
; ===== setlvl: r5 = 構造体。Level = Return x 倍率 / 64 (127 で頭打ち) を +0x25 に書いて反映 =====
setlvl:     mov.l   #RAMV,r1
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
            bf      sl_ok
            mov     r1,r0
sl_ok:      mov     r5,r2
            add     #37,r2
            mov.l   #APPLY,r3
            jmp     @r3                     ; 反映して呼び出し元へ
            mov.b   r0,@r2
            .pool
'''

P1_SRC = '''
; ===== Reverb Time (P1): r5 = 構造体、r7 = P1。Time = 表 [Character][P1] =====
p1:         mov     #34,r0
            mov.b   @(r0,r5),r0
            extu.b  r0,r1
            mov     #5,r2
            cmp/hi  r2,r1
            bf      p1_c
            mov     r2,r1                   ; Delay / Panning Delay の型 (XG の種類では使わない) は Plate の行
p1_c:       mov     #70,r2
            mulu.w  r1,r2
            sts     macl,r1
            extu.b  r7,r0
            mov     #69,r2
            cmp/hi  r2,r0
            bf      p1_v
            mov     r2,r0
p1_v:       add     r1,r0
            mov.l   #P1_TABLE,r1
            mov.b   @(r0,r1),r4
            extu.b  r4,r4
            mov.l   #P1_STORE,r1
            jmp     @r1                     ; +0x26 に書いて反映 (純正の続き)
            nop
            .pool
'''


def _sub(src, names):
    for k, v in sorted(names.items(), key=lambda kv: -len(kv[0])):
        src = src.replace('#' + k, '#%d' % v)
    return src


def calib():
    c = json.load(open(CALIB))
    order = ['HALL1', 'HALL2', 'ROOM1', 'ROOM2', 'ROOM3', 'STAGE1', 'STAGE2', 'PLATE', 'WHITE ROOM', 'TUNNEL', 'CANYON', 'BASEMENT']
    types = [c['types'][n] for n in order]
    scale = [t.get('scale') or max(1, min(255, round(64 * 10 ** ((t['mu_level'] - t['sc_level']) / 20)))) for t in types]
    return types, scale, c['p1_time']


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    types, scale, p1 = calib()
    out = []
    tab = bytearray(rd(TYPE_TABLE, 48))
    for k, t in enumerate(types):
        assert (tab[4 * k], tab[4 * k + 1]) == (t['msb'], t['lsb']), k
        tab[4 * k + 2], tab[4 * k + 3] = t['char'], t['time']
    out.append((TYPE_TABLE - BASE, bytes(tab)))
    names = dict(APPLY=APPLY, GETREV=GETREV, RAMV=RAMV, SCALE_TABLE=SCALE_TABLE, TYPE_BACK=TYPE_BACK, RET_BACK=RET_BACK,
                 P1_TABLE=P1_TABLE, P1_STORE=P1_STORE)
    stub, labels = SA.assemble(STUB, _sub(STUB_SRC, names))
    assert STUB + len(stub) <= P1_TABLE
    p1c, _ = SA.assemble(P1_AT, _sub(P1_SRC, names))
    assert P1_AT + len(p1c) <= P1_END, hex(P1_AT + len(p1c))
    assert rd(0x21e254, 4) == GETREV.to_bytes(4, 'big')
    assert rd(TYPE_AT, 12) == TYPE_OLD, rd(TYPE_AT, 12).hex()
    assert rd(RET_POOL, 4) == RET_OLD.to_bytes(4, 'big')
    assert all(b == 0xff for b in rd(STUB, LIMIT - STUB))
    hi, lo = (STUB >> 16) & 0xff, (STUB >> 8) & 0xff
    assert STUB & 0xff == 0 and hi < 0x80
    jump = [0xe000 | hi, 0x4018, 0xcb00 | lo, 0x4018, 0x402b, 0x0009]   # mov #hi,r0 ; shll8 ; or #lo ; shll8 ; jmp @r0 ; nop
    out += [(TYPE_AT - BASE, b''.join(w.to_bytes(2, 'big') for w in jump)),
            (RET_POOL - BASE, labels['ret_stub'].to_bytes(4, 'big')),
            (P1_AT - BASE, p1c + b'\x00\x09' * ((P1_END - P1_AT - len(p1c)) // 2)),
            (STUB - BASE, stub),
            (P1_TABLE - BASE, bytes(v for row in p1 for v in row)),
            (SCALE_TABLE - BASE, bytes(scale))]
    return out


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    t, s, _ = calib()
    print('倍率', s)
    print('\n'.join(script_lines()))
