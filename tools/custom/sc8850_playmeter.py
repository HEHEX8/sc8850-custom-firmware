#!/usr/bin/env python3
"""Play-screen meter bars drawn in one pass (the 16-part screen's level meters).

0x29411e(part R4, level R5, peak R6) draws one part's bar: cell = (33 - H) / H with H = word 0x2805ec (1: the cell is
rows 15-47), x = byte 8 + (part & 15) of the frame buffer row, fill = level * cell / 127 rows up from row 47, the peak
mark one row at 47 - peak * cell / 127. The original takes three 32-step divisions (internal ROM 0x4a4) and three
calls of the column writer 0x273f22 (clear 33 rows, fill, peak), all from flash: about 2,000 states a bar, up to 16 bars
per refresh at 40 refreshes a second.

The replacement looks the two heights up in a 128-entry table and writes the 33 bytes of the column once: 0x7c (dots 1-5)
where the row is in the fill or is the peak row, 0 elsewhere, exactly what the three passes leave (a negative level: the clear only, as the original). A level above 127,
a peak outside 0-127 or H != 1 goes to the original code. R8-R14, MACH and MACL are untouched; the LCD dirty word is set
as 0x273f22 sets it. The first six instructions of 0x29411e become a jump to the stub (the stub's address sits in the
replaced bytes themselves, at the 4-aligned 0x294124); the stub replays them for the fallback and continues at 0x29412a.

    local/venv/bin/python tools/custom/sc8850_playmeter.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
ENTRY, CONTINUE = 0x29411e, 0x29412a
ORIG_HEAD = bytes.fromhex('2fe62fd62fc62fb64f224f12')
H_WORD = 0x2805ec
STUB = 0x2b7800
TABLE = 0x2b7900
FB, DIRTY = 0x10549f0, 0x105eeec
TOP, BOTTOM, CELL = 15, 47, 32
FILL = 0x7c


def table():
    return bytes(level * CELL // 127 for level in range(128))


def stub(fast=False):
    """fast (2026-12-19、Build 0167、開発版): 33 行を 1 行ずつ比べて書く代わりに、0 の行・塗る行をそれぞれ比べずに書き、ピークの行を最後に 1 つ書く
    (書き終えた列のバイトは元と同じ。描くのは裏の絵なので、途中の形は見えない)。"""
    a = Asm(STUB)
    a.w += [0x655f, 0x666f]                 # exts.w r5,r5 ; exts.w r6,r6
    a.w += [0xe07f, 0x3507]                 # mov #127,r0 ; cmp/gt r0,r5        level > 127
    a.br(0x89, 'orig')
    a.w += [0x3606]                         # cmp/hi r0,r6                       peak > 127 or < 0
    a.br(0x89, 'orig')
    a.lit(1, H_WORD)
    a.w += [0x6011, 0x8801]                 # mov.w @r1,r0 ; cmp/eq #1,r0
    a.br(0x8b, 'orig')
    a.lit(1, TABLE)
    a.w += [0x6063, 0x001c, 0xe22f, 0x3208]  # r0 = peak ; r0 = px[peak] ; r2 = 47 ; r2 -= r0   peak row
    a.w += [0x4511]                         # cmp/pz r5
    a.br(0x8b, 'nofill')
    a.w += [0x6053, 0x001c, 0xe72f, 0x3708]  # r0 = level ; r0 = px[level] ; r7 = 47 - px      first fill row
    a.br(0xa0, 'col')
    a.w += [0x0009]
    a.label('nofill')                       # level < 0: the original draws neither the fill nor the peak
    a.w += [0xe730, 0xe230]                 # r7 = 48, r2 = 48: no row reaches them
    a.label('col')
    a.w += [0x6043, 0xc90f, 0x7008]         # r0 = 8 + (part & 15)
    a.lit(3, FB + TOP * 27)
    if fast:
        a.w += [0x330c, 0x6133]                 # r3 = row 15 byte ; r1 = r3
        a.w += [0x6473, 0x74f1, 0x4415]         # r4 = r7 - 15 (0 の行の数) ; cmp/pl r4
        a.br(0x8b, 'fill')
        a.w += [0xe000]                         # r0 = 0
        a.label('z')
        a.w += [0x2300, 0x4410]                 # mov.b r0,@r3 ; dt r4
        a.br(0x8f, 'z')                         # bf/s z
        a.w += [0x731b]                         # (遅延枠) r3 += 27
        a.label('fill')
        a.w += [0xe430, 0x3478, 0x4415]         # r4 = 48 - r7 (塗る行の数) ; cmp/pl r4
        a.br(0x8b, 'peak')
        a.w += [0xe000 | FILL]
        a.label('f')
        a.w += [0x2300, 0x4410]
        a.br(0x8f, 'f')
        a.w += [0x731b]
        a.label('peak')
        a.w += [0x3273]                         # cmp/ge r7,r2: ピークの行が塗る行の中 (または 48) なら書かない
        a.br(0x89, 'done')
        a.w += [0x6023, 0x70f1, 0x6403, 0x4000, 0x304c, 0x6403, 0x4008, 0x4000, 0x304c]   # r0 = (r2 - 15) * 27 (MACH / MACL は使わない)
        a.w += [0x310c, 0xe000 | FILL, 0x2100]  # mov.b #FILL,@(r1 + r0)
        a.label('done')
        a.lit(1, DIRTY)
        a.w += [0xe001, 0x2101]                 # LCD dirty
        a.w += [0x000b, 0x0009]                 # rts ; nop
        a.label('orig')
        a.w += [0x2fe6, 0x2fd6, 0x2fc6, 0x2fb6, 0x4f22, 0x4f12]
        a.lit(0, CONTINUE)
        a.w += [0x402b, 0x0009]
        return a.finish()
    a.w += [0x330c, 0xe40f, 0xe62f]         # r3 = row 15 byte ; r4 = 15 ; r6 = 47
    a.label('row')
    a.w += [0xe000, 0x3473]                 # r0 = 0 ; cmp/ge r7,r4             row >= first fill row
    a.br(0x89, 'set')
    a.w += [0x3420]                         # cmp/eq r2,r4                       row == peak row
    a.br(0x8b, 'store')
    a.label('set')
    a.w += [0xe000 | FILL]
    a.label('store')
    a.w += [0x2300, 0x731b, 0x7401, 0x3467]  # mov.b r0,@r3 ; r3 += 27 ; r4 += 1 ; cmp/gt r6,r4
    a.br(0x8b, 'row')
    a.lit(1, DIRTY)
    a.w += [0xe001, 0x2101]                 # LCD dirty
    a.w += [0x000b, 0x0009]                 # rts ; nop
    a.label('orig')
    a.w += [0x2fe6, 0x2fd6, 0x2fc6, 0x2fb6, 0x4f22, 0x4f12]   # the six replaced instructions
    a.lit(0, CONTINUE)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    return a.finish()


def image_patches(img=None, fast=False):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    assert rd(ENTRY, 12) == ORIG_HEAD, rd(ENTRY, 12).hex()
    assert int.from_bytes(rd(H_WORD, 2), 'big') == 1
    # mov.l @(1,PC),r1 (literal at 0x294124) ; jmp @r1 ; nop ; <stub address> ; nop
    hook = b''.join(x.to_bytes(2, 'big') for x in (0xd101, 0x412b, 0x0009)) + STUB.to_bytes(4, 'big') + (0x0009).to_bytes(2, 'big')
    assert len(hook) == 12 and (ENTRY + 6) % 4 == 0
    code = stub(fast)
    assert STUB + len(code) <= TABLE
    return [(STUB - BASE, code), (TABLE - BASE, table()), (ENTRY - BASE, hook)]


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
