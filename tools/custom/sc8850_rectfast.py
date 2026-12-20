#!/usr/bin/env python3
"""液晶のフレームバッファーで、四角を塗る / 消す処理を速くする。

0x2736e4 (塗る) と 0x273734 (消す) は (x1, y1, x2, y2) を受け、角を並べ直して、横線の処理 0x2731ec / 0x27329c (x1, y, x2) を
点の行ごとに 1 回呼ぶ。横線は毎回 x1 を x / 6、x % 6 に分け直し、バイトを順にたどる。音量のメーターの棒は細い四角を
1 行ずつ描き直すので、ALL 画面 (16 / 32 / 64 パート) の更新の時間の大半がこの横線だった。

代わりの処理は、バイトとマスクを 1 回だけ求め、あとは行ごとに 1 つか 2 つのバイトに触る。結果は横線の処理とまったく同じ
(バイトの点 r はビット 7 - r。マスクは ROM の表 0x23fdd0 (r から) と 0x23fdd8 (先頭の n 個) から): 1 バイトに収まる横線
(r + n < 6) は tbl0[r] & tbl1[r + n] を OR / 消す。始まりが半端で 2 バイトにまたがる横線 (r > 0、0 <= r + n - 6 < 6) は、
1 つ目のバイトに tbl0[r]、次に tbl1[r + n - 6] (横線がバイトの境で終わるときは何もしない。tbl1[0] = 0)。ほかの形や、x が 0-255 の外のときは、引数に触らずに元の処理へ回す。
プログラム ROM の定数プールで 0x2736e4 / 0x273734 を持つ枠は、すべて代わりの処理へ向ける。

    local/venv/bin/python tools/custom/sc8850_rectfast.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402
from sc8850_drawfast import MOD_TABLE, DIV_TABLE  # noqa: E402

BASE = 0x200000
FILL_STUB = 0x2b5700
CLEAR_STUB = 0x2b5800
ROM_FILL, ROM_CLEAR = 0x2736e4, 0x273734
TBL0, TBL1 = 0x23fdd0, 0x23fdd8
FB, LCD_DIRTY = 0x10549f0, 0x105eeec


def rect_stub(org, clear, original):
    a = Asm(org)
    a.w += [0x2f86, 0x2f96, 0x2fa6]         # push r8, r9, r10
    # x1 -> r0、x2 -> r1 (符号付きの語)、並べ直す
    a.w += [0x604f, 0x616f, 0x3017]         # exts.w r4,r0 ; exts.w r6,r1 ; cmp/gt r1,r0
    a.br(0x8b, 'xok')                       # bf xok
    a.w += [0x6203, 0x6013, 0x6123]         # mov r0,r2 ; mov r1,r0 ; mov r2,r1
    a.label('xok')
    a.w += [0x4011]                         # cmp/pz r0
    a.br(0x8b, 'orig')                      # bf orig
    a.w += [0x6213, 0x4219, 0x2228]         # mov r1,r2 ; shlr8 r2 ; tst r2,r2
    a.br(0x8b, 'orig')                      # bf orig (x2 >= 256)
    a.w += [0x3108, 0x7101]                 # sub r0,r1 ; add #1,r1        r1 = n
    a.lit(2, MOD_TABLE)
    a.w += [0x032c, 0x633c]                 # mov.b @(r0,r2),r3 ; extu.b r3,r3   r3 = r (x1 % 6)
    a.lit(2, DIV_TABLE)
    a.w += [0x022c, 0x622c]                 # mov.b @(r0,r2),r2 ; extu.b r2,r2   r2 = x1 / 6
    a.w += [0x6033, 0x301c]                 # mov r3,r0 ; add r1,r0             r0 = r + n
    a.lit(8, TBL0)
    a.lit(9, TBL1)
    a.w += [0xea06, 0x30a3]                 # mov #6,r10 ; cmp/ge r10,r0
    a.br(0x89, 'multi')                     # bt multi
    a.w += [0x009c, 0x6a03, 0x6033,         # mov.b @(r0,r9),r0 ; mov r0,r10 ; mov r3,r0
            0x008c, 0x20a9, 0xe900]         # mov.b @(r0,r8),r0 ; and r10,r0 ; mov #0,r9
    a.br(0xa0, 'rows')                      # bra rows   (遅延スロット / delay slot は次)
    a.w += [0x0009]
    a.label('multi')
    a.w += [0x2338]                         # tst r3,r3
    a.br(0x89, 'orig')                      # bt orig (r = 0)
    a.w += [0x70fa, 0x30a3]                 # add #-6,r0 (rem) ; cmp/ge r10,r0
    a.br(0x89, 'orig')                      # bt orig (3 バイト以上)
    a.w += [0x099c, 0x6033, 0x008c]         # mov.b @(r0,r9),r9 (tbl1[rem]、rem 0 なら 0) ; mov r3,r0 ; mov.b @(r0,r8),r0
    a.label('rows')
    if clear:
        a.w += [0x6007, 0x6997]             # not r0,r0 ; not r9,r9
    # y1 -> r10、y2 -> r1 を並べ直す。行の数 = y2 - y1 + 1
    a.w += [0x6a5f, 0x617f, 0x3a17]         # exts.w r5,r10 ; exts.w r7,r1 ; cmp/gt r1,r10
    a.br(0x8b, 'yok')
    a.w += [0x63a3, 0x6a13, 0x6133]         # mov r10,r3 ; mov r1,r10 ; mov r3,r1
    a.label('yok')
    a.w += [0x31a8, 0x7101]                 # sub r10,r1 ; add #1,r1
    # r8 = FB + y1 * 27 + x1 / 6
    a.w += [0x68a3, 0x4808, 0x6383, 0x4300, 0x4308,   # r8 = 4y ; r3 = 32y
            0x3388, 0x33a8, 0x332c]         # sub r8,r3 (28y) ; sub r10,r3 (27y) ; add r2,r3
    a.lit(8, FB)
    a.w += [0x383c]                         # add r3,r8
    a.label('loop')
    op = 0x2039 if clear else 0x203b        # and / or  下で rm=r0 を r3 へ
    a.w += [0x6380, (0x2309 if clear else 0x230b), 0x2830,   # mov.b @r8,r3 ; and/or r0,r3 ; mov.b r3,@r8
            0x6a83, 0x7a01, 0x63a0,         # mov r8,r10 ; add #1,r10 ; mov.b @r10,r3
            (0x2399 if clear else 0x239b), 0x2a30,   # and/or r9,r3 ; mov.b r3,@r10
            0x781b, 0x4110]                 # add #27,r8 ; dt r1
    a.br(0x8b, 'loop')                      # bf loop
    a.lit(3, LCD_DIRTY)
    a.w += [0xe201, 0x2321]                 # mov #1,r2 ; mov.w r2,@r3
    a.w += [0x6af6, 0x69f6, 0x000b, 0x68f6]  # pop r10, r9 ; rts ; pop r8
    a.label('orig')
    a.w += [0x6af6, 0x69f6, 0x68f6]         # pop r10, r9, r8
    a.lit(2, original)
    a.w += [0x422b, 0x0009]                 # jmp @r2 ; nop
    del op
    return a.finish()


def literal_slots(img):
    out = []
    for i in range(0, len(img) - 3, 4):
        v = int.from_bytes(img[i:i + 4], 'big')
        if v in (ROM_FILL, ROM_CLEAR) and 0x87000 <= i < 0xa0000:
            out.append((BASE + i, v))
    return out


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    fill, clear = rect_stub(FILL_STUB, False, ROM_FILL), rect_stub(CLEAR_STUB, True, ROM_CLEAR)
    assert FILL_STUB + len(fill) <= CLEAR_STUB and CLEAR_STUB + len(clear) <= CLEAR_STUB + 0x100
    out = [(FILL_STUB - BASE, fill), (CLEAR_STUB - BASE, clear)]
    for slot, v in literal_slots(img):
        out.append((slot - BASE, (FILL_STUB if v == ROM_FILL else CLEAR_STUB).to_bytes(4, 'big')))
    return out


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
