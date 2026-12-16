#!/usr/bin/env python3
"""XG モードの CC7 (Volume) に音色ごとの倍率を掛ける (第 112 回、データ ROM の写しで直しきれなかった XG の音色の大きさ)。
表は local/definitions/xg_cc7_scale.json (local/analysis/xg_calib/part_scale_fit.py が作る、"LSB PC(0 始まり)": 倍率 /128)。

純正: CC の表 0x200468 (CC7) の処理 0x207e3a が、チャンネルのパートの並び (r5、次は +0x25c) を回り、受ける設定 (+0x39e bit 3、+0x39f bit 2) の
パートの +0x435 / +0x3a4 に値をそのまま書き、最後に @0x1052894 の音量の更新へ跳ぶ。8850 の Volume は 40·log10(値/127) dB (2 台で同じ、第 112 回)。
XG On で切られる Rcv NRPN を ON に戻す (0135 から、XGON_POOLS)。
直すこと (0130 から: プログラム・チェンジでも掛け直す、XG On で覚えた値を 100 に): XG モードのときは、パートのいまの音色 (+0x415 = 119 = XG の通常の音色の表のとき、+0x39c = XG の LSB、+0x39d = PC。エミュで確かめた) を表で引き、値 x 倍率 / 128 (127 で止める) を書く。
  ドラムのパート (+0x14 が 0 でない) には掛けない (0131 までは XG の PC 16 の Power Kit に旋律の LSB 0 PC 16 の倍率が掛かり 8.6 dB 小さかった)。
  GS モードは純正の処理へ。弱点: CC7 のあとで音色だけを替えたパートは、次の CC7 まで前の音色の倍率のまま

    local/venv/bin/python tools/custom/sc8850_xgvol.py      (progpatch の行)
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
ORG, TAB, LIMIT = 0x2b3100, 0x2b3300, 0x2b3f00          # 空きフラッシュ (0x2b3064〜0x2b4000、fastcopy 0x2b4000〜 の手前)
CC7_POOL, OLD7, UPD = 0x200468, 0x207e3a, 0x1052894
PC_POOL, OLDPC = 0x2013b0, 0x208156                     # プログラム・チェンジの処理 (r4 = チャンネルのパートの並び)
PBASE, RAW = 0x103bac4, 0x1013700                       # パートの構造体 (0x450 B x 64)、覚えた CC7 (64 B、0x1004d34〜0x1013740 はファームが使わない)
XGON_POOLS, OLDM, OLDD = ((0x21e024, 0x21e028), (0x20d4b0, 0x20d4b4)), 0x209f42, 0x20a0c8   # XG On のパートのループ (XG 中から 0x21df7e〜 / GS から 0x20d3de〜) が呼ぶ旋律 / ドラムのパートの処理の pool 語
NEXT = None                                             # XG On のあとの続き (sc8850_xgvar.py の xgon)。enable() が入れる
SCALE = os.path.join(paths.ROOT, 'local', 'definitions', 'xg_cc7_scale.json')

SRC = '''
; ===== CC7 (CC の表 0x200468 から): r4 = 値、r5 = チャンネルのパートの並び =====
cc7:        mov.l   #XGFLAG,r1
            mov.w   @r1,r0
            tst     r0,r0
            bf      c7_xg
            mov.l   #OLD7,r0                ; GS: 純正の処理
            jmp     @r0
            nop
c7_xg:      sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   @r5,r6
c7_loop:    tst     r6,r6
            bt      c7_done
            mov.l   #0x39e,r0
            mov.b   @(r0,r6),r0
            tst     #8,r0
            bt      c7_next
            mov.l   #0x39f,r0
            mov.b   @(r0,r6),r0
            tst     #4,r0
            bt      c7_next
            bsr     pidx
            nop
            cmp/pz  r0
            bf      c7_noraw
            mov.l   #RAW,r1
            mov.b   r4,@(r0,r1)             ; 元の値を覚える (プログラム・チェンジで掛け直す)
c7_noraw:   extu.b  r4,r8
            bsr     scale
            nop
            mov.l   #0x435,r0
            mov.b   r8,@(r0,r6)
            mov.l   #0x3a4,r0
            mov.b   r8,@(r0,r6)
c7_next:    mov.l   #0x25c,r0
            bra     c7_loop
            mov.l   @(r0,r6),r6
c7_done:    mov.l   @r15+,r8
            lds.l   @r15+,pr
            mov.l   #UPD,r3                 ; 純正と同じ音量の更新へ (r4 / r5 は入ったときのまま)
            mov.l   @r3,r2
            jmp     @r2
            nop
; ===== プログラム・チェンジ (表 0x2013b0 から): r4 = チャンネルのパートの並び。純正の処理のあと、XG なら覚えた CC7 x 新しい音色の倍率を書き直す =====
pc:         sts.l   pr,@-r15
            mov.l   r4,@-r15
            mov.l   #OLDPC,r0
            jsr     @r0
            nop
            mov.l   @r15+,r4
            mov.l   r0,@-r15                ; 純正の戻り値を保つ
            mov.l   #XGFLAG,r1
            mov.w   @r1,r0
            tst     r0,r0
            bt      pc_ret
            mov.l   r8,@-r15
            mov.l   @r4,r6
pc_loop:    tst     r6,r6
            bt      pc_done
            mov.l   #0x415,r0
            mov.b   @(r0,r6),r0
            cmp/eq  #119,r0
            bf      pc_next
            bsr     pidx
            nop
            cmp/pz  r0
            bf      pc_next
            mov.l   #RAW,r1
            mov.b   @(r0,r1),r8
            extu.b  r8,r8
            bsr     scale
            nop
            mov.l   #0x435,r0
            mov.b   r8,@(r0,r6)
            mov.l   #0x3a4,r0
            mov.b   r8,@(r0,r6)
pc_next:    mov.l   #0x25c,r0
            bra     pc_loop
            mov.l   @(r0,r6),r6
pc_done:    mov.l   @r15+,r8
pc_ret:     mov.l   @r15+,r0
            lds.l   @r15+,pr
            rts
            nop
; ===== XG On のあと (Chorus の改造の XGON_NEXT から): 覚えた CC7 を 100 (XG On のあとの既定) に、続きへ =====
init:       mov.l   #RAW,r1
            mov     #100,r0
            mov     #64,r2
in_l:       mov.b   r0,@r1
            dt      r2
            bf/s    in_l
            add     #1,r1
            mov.l   #NEXT,r0
            jmp     @r0
            nop
; ===== XG On のパートごとのループ (XG 中から 0x21df7e〜、GS から 0x20d3de〜) の最後に呼ぶ処理を包む: 純正のあとで Rcv NRPN (+0x39e bit 7) を ON に (0135 から)。
; 純正の XG On はこのループで全パートの Rcv NRPN を切るが、XG の仕様 (MU) の既定は ON。切られたままだとパートの NRPN 01 xx もドラムの NRPN も効かない =====
nrpn_m:     mov.l   #OLDM,r0                ; 旋律のパート (0x209f42)
            bra     nrpn_c
            nop
nrpn_d:     mov.l   #OLDD,r0                ; ドラムのパート (0x20a0c8)
nrpn_c:     sts.l   pr,@-r15
            mov.l   r4,@-r15
            jsr     @r0
            nop
            mov.l   @r15+,r4
            mov.l   #0x39e,r1
            add     r4,r1
            mov.b   @r1,r2
            mov     #-128,r3
            or      r3,r2
            mov.b   r2,@r1
            lds.l   @r15+,pr
            rts
            nop
; ===== pidx: r6 = パートの構造体 → r0 = パートの番号 (0〜63)、構造体でなければ −1。r1〜r3 を使う =====
pidx:       mov.l   #PBASE,r1
            mov     r6,r0
            sub     r1,r0
            mov.l   #0x450,r2
            mov     #0,r1
pi_l:       cmp/hs  r2,r0
            bf      pi_end
            sub     r2,r0
            add     #1,r1
            mov     #64,r3
            cmp/hs  r3,r1
            bt      pi_bad
            bra     pi_l
            nop
pi_end:     tst     r0,r0
            bf      pi_bad
            rts
            mov     r1,r0
pi_bad:     rts
            mov     #-1,r0
; ===== scale: r6 = パート、r8 = 値 → r8 = 値 x 倍率 / 128 (旋律のパートで XG の通常の音色の表のときだけ、127 で止める)。r0〜r3 を使う =====
scale:      mov     #0x14,r0
            mov.b   @(r0,r6),r0
            tst     r0,r0                   ; ドラムのパート (+0x14 = ドラム・セットアップ、0 でなければドラム) には掛けない (0132 から)
            bf      sc_ret
            mov.l   #0x415,r0
            mov.b   @(r0,r6),r0
            cmp/eq  #119,r0
            bf      sc_ret
            mov.l   #0x39c,r0
            mov.b   @(r0,r6),r1
            extu.b  r1,r1                   ; XG の LSB (XG モードでは +0x39c に入る)
            mov.l   #0x39d,r0
            mov.b   @(r0,r6),r2
            extu.b  r2,r2                   ; PC
            mov.l   #TAB,r3
sc_find:    mov.b   @r3,r0
            cmp/eq  #-1,r0
            bt      sc_ret
            extu.b  r0,r0
            cmp/eq  r1,r0
            bf      sc_nx
            mov.b   @(1,r3),r0
            extu.b  r0,r0
            cmp/eq  r2,r0
            bf      sc_nx
            mov.b   @(2,r3),r0
            extu.b  r0,r0
            mulu.w  r0,r8
            sts     macl,r8
            shlr2   r8
            shlr2   r8
            shlr2   r8
            shlr    r8                      ; / 128
            mov     #127,r1
            cmp/hi  r1,r8
            bf      sc_ret
            rts
            mov     r1,r8
sc_nx:      bra     sc_find
            add     #3,r3
sc_ret:     rts
            nop
            .pool
'''


def _sub(src, names):
    for k, v in sorted(names.items(), key=lambda kv: -len(kv[0])):
        src = src.replace('#' + k, '#%d' % v)
    return src


def table():
    sc = json.load(open(SCALE))['scale']
    out = b''.join(bytes([int(k.split()[0]), int(k.split()[1]), v]) for k, v in sorted(sc.items(), key=lambda kv: [int(x) for x in kv[0].split()]))
    return out + b'\xff'


def build():
    names = dict(OLDM=OLDM, OLDD=OLDD, XGFLAG=XB.XGFLAG, OLD7=OLD7, UPD=UPD, TAB=TAB, OLDPC=OLDPC, PBASE=PBASE, RAW=RAW, NEXT=NEXT if NEXT is not None else 0)
    return SA.assemble(ORG, _sub(SRC, names))


def enable():
    """XG On の続きをこの改造の init に (sc8850_mods.py が XC / XV の enable のあとで呼ぶ): XC → init → XV の xgon"""
    global NEXT
    import sc8850_xgcho as XC
    NEXT = XC.XGON_NEXT
    XC.XGON_NEXT = build()[1]['init']


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    assert NEXT is not None, 'enable() を先に'
    code, lab = build()
    assert ORG + len(code) <= TAB, hex(ORG + len(code))
    t = table()
    assert TAB + len(t) <= LIMIT
    assert rd(CC7_POOL, 4) == OLD7.to_bytes(4, 'big'), rd(CC7_POOL, 4).hex()
    assert all(b == 0xff for b in rd(ORG, LIMIT - ORG))
    assert rd(PC_POOL, 4) == OLDPC.to_bytes(4, 'big'), rd(PC_POOL, 4).hex()
    out = [(ORG - BASE, code), (TAB - BASE, t), (CC7_POOL - BASE, lab['cc7'].to_bytes(4, 'big')), (PC_POOL - BASE, lab['pc'].to_bytes(4, 'big'))]
    for pm, pd in XGON_POOLS:
        assert rd(pm, 4) == OLDM.to_bytes(4, 'big') and rd(pd, 4) == OLDD.to_bytes(4, 'big')
        out += [(pm - BASE, lab['nrpn_m'].to_bytes(4, 'big')), (pd - BASE, lab['nrpn_d'].to_bytes(4, 'big'))]
    return out


if __name__ == '__main__':
    print('\n'.join(f'progpatch {o:x} ' + ' '.join(f'{b:02x}' for b in d) for o, d in image_patches()))
