#!/usr/bin/env python3
"""XG モードの音色・キットの選び方を MU に近づける (第 106 回)。データ ROM の XG 版 xg2 (tools/custom/sc8850_xgdata.py) と組む。

1. msb 64 / 65 (XG の LSB 64 / 65 = Other Waves): 0x20a29a (音色の項目を求める) は msb が 64 / 65 ならユーザー音色の道へ分かれる。
   パートの LSB の欄 (+0x415) が 119 (XG の表、XG モードの選び方は必ずここを 119 にする) のときは分けない。
   同じ 8 命令の中で書き換える (0x20a2a8-0x20a2b6):
       mov.w @(0x20a310),r0 (= 0x415) ; mov.b @(r0,r4),r0 ; cmp/eq #119,r0 ; bt 0x20a324
       mov.b @r14,r0 ; shlr r0 ; cmp/eq #32,r0 ; bf 0x20a324          (64 / 65 だけが 32 になる)
   GS の LSB 0〜4 のユーザー音色 (MSB 64 / 65) はそのまま。GS の LSB 119 (隠しの XG の表) は XG と同じになる。
2. SysEx 08 nn 01 = 64 (XG の SFX): 0x21e4fc は LSB の欄に 125 を書いていた (msb は 64 のまま → ユーザー音色の道)。
   CC の道 (0x2084ce) と同じく msb を 125 (SFX の行)、LSB の欄を 119 にする: 0x21e4fc の pool 語を 0x39c に、
   分岐を 0x21e50c (LSB の欄に 119 を書く所) へ。
3. MSB 126 のキット: CC の道は PC + 120 (不具合 #10 の修正で PC 8 以上は 127 = キットなし)、SysEx の道は PC + 119 (1 ずれ、範囲なし)。
   どちらも MU の MSB 126 の 8 キットを表で行の番号 120〜124 に写す (MAP126)。ほかの PC は 127 (データ ROM で 0xFF = 無視)。
   CC: #10 の stub (0x2b6520) を差し替え、SysEx: 0x21e4c6-0x21e4da (11 命令) を stub の呼び出しに。

    local/venv/bin/python tools/custom/sc8850_xgbank.py > patch.txt      (xptrace progpatch の行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_bugfix as BF  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2db800, 0x2dbc00         # 空きフラッシュ (resetfast 0x2db000-0x2db600 と usbflash 0x2dc000- の間)
TBL = ORG + 0x100                       # PC → 行の番号 (35 バイト)

# MU の MSB 126 のキット (PC は 0 始まり) → XG のドラムの行 (データ ROM 0x10a74e) の番号。データ ROM の xg2 が 122〜124 にキットを置く
MAP126 = {0: 120,                       # SFX Kit 1
          1: 121,                       # SFX Kit 2
          16: 122, 17: 122, 18: 122,    # Techno Kit K/S / Hi / Lo → TECHNO
          32: 123,                      # Sakura Kit → ASIA
          33: 124,                      # Small Latin Kit → ETHNIC
          34: 123}                      # China Kit → ASIA
NO_KIT = 127

USER_AT = 0x20a2a8
USER_OLD = bytes.fromhex('60e0600c8840890388418901a0360009')
USER_NEW = bytes.fromhex('9032004c887789396 0e040018820 8b35'.replace(' ', ''))
SFX_AT, SFX_OLD, SFX_NEW = 0x21e4fc, bytes.fromhex('9021e37da007'), bytes.fromhex('9020e37da004')
SYX_AT = 0x21e4c6
SYX_OLD = bytes.fromhex('60e2913a001c600c887e8b0462e29036032c73770234')
CC_STUB, CC_CONTINUE = BF.XG_STUB, BF.XG_CONTINUE

SRC = '''
; ===== map126: r2 = PC (0-255) → r1 = XG のドラムの行の番号 (MSB 126)。r0 / r3 を壊す =====
map126:     mov     #35,r3
            cmp/hs  r3,r2
            bt/s    m_out
            mov     #127,r1
            mov.l   #TBL,r3
            mov     r2,r0
            mov.b   @(r0,r3),r1
            extu.b  r1,r1
m_out:      rts
            nop
; ===== syx126: r4 = パート。SysEx の道の MSB 126 の PC (PC + 119 の代わり) =====
syx126:     sts.l   pr,@-r15
            mov.w   #0x39c,r0
            mov.b   @(r0,r4),r0
            extu.b  r0,r0
            cmp/eq  #126,r0
            bf      s_ret
            mov.w   #0x39d,r0
            mov.b   @(r0,r4),r2
            bsr     map126
            extu.b  r2,r2
            mov.w   #0x39d,r0
            mov.b   r1,@(r0,r4)
s_ret:      lds.l   @r15+,pr
            rts
            nop
            .pool
'''

CC_SRC = '''
; ===== CC の道の MSB 126 (#10 の stub の代わり): 0x2085ec の hook から jmp で来る。r4 = パート、r5 = 0 を保つ =====
cc126:      mov.w   #0x39d,r0
            mov.b   @(r0,r4),r2
            mov.l   #MAP126,r1
            jsr     @r1
            extu.b  r2,r2
            mov.w   #0x39d,r0
            mov.b   r1,@(r0,r4)
            mov.l   #CONT,r1
            jmp     @r1
            nop
            .pool
'''


def code():
    c, labels = SA.assemble(ORG, SRC.replace('#TBL', f'#{TBL:#x}'))
    assert ORG + len(c) <= TBL
    tbl = bytes(MAP126.get(pc, NO_KIT) for pc in range(35))
    return c, tbl, labels


def syx_hook(syx):
    """0x21e4c6 の 11 命令: パートを r4 に、stub の番地を r0 に組んで呼ぶ (pool が無いので命令で組む)。"""
    assert syx >> 16 == 0x2d
    w = [0x64e2,                            # mov.l @r14,r4
         0xe02d, 0x4018,                    # mov #0x2d,r0 ; shll8 r0
         0xcb00 | ((syx >> 8) & 0xff), 0x4018,   # or #hi,r0 ; shll8 r0
         0xcb00 | (syx & 0xff),             # or #lo,r0
         0x400b, 0x0009,                    # jsr @r0 ; nop
         0x0009, 0x0009, 0x0009]            # nop x 3 → 0x21e4dc へ
    return b''.join(x.to_bytes(2, 'big') for x in w)


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    assert rd(USER_AT, 16) == USER_OLD, rd(USER_AT, 16).hex()
    assert rd(0x20a310, 2) == b'\x04\x15' and rd(0x21e540, 2) == b'\x03\x9c'
    assert rd(SFX_AT, 6) == SFX_OLD, rd(SFX_AT, 6).hex()
    assert rd(SYX_AT, 22) == SYX_OLD, rd(SYX_AT, 22).hex()
    assert all(b == 0xff for b in rd(ORG, LIMIT - ORG))
    c, tbl, labels = code()
    map126, syx = labels['map126'], labels['syx126']
    assert map126 == ORG and syx < ORG + 0x100
    cc, _ = SA.assemble(CC_STUB, CC_SRC.replace('#MAP126', f'#{map126:#x}').replace('#CONT', f'#{CC_CONTINUE:#x}'))
    assert len(cc) <= 0x40
    return [(USER_AT - BASE, USER_NEW), (SFX_AT - BASE, SFX_NEW), (SYX_AT - BASE, syx_hook(syx)),
            (ORG - BASE, c), (TBL - BASE, tbl), (CC_STUB - BASE, cc)]


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
