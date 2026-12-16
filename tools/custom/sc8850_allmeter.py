#!/usr/bin/env python3
"""ALL-screen meter bars drawn directly (PART< + PART> together; 16-A / 32-AB / 32-CD / 64PART).

0x2882bc(part R4, level R5, peak R6) draws one part's bar for the current view (word 0x105ffd4: 0 16-A, 1 32-AB,
2 32-CD, 3 64PART). The original computes, with 32-step divisions each time:
    n = rows of the view (0x278018: 1, 2, 2, 4), cell = (33 - n) / n           (32, 15, 15, 7)
    q = part (32-CD: part - 32; out of the view's range: nothing drawn)
    bottom = 47 - (cell + 1) * (q / 16),  x = 49 + 6 * (q % 16)  (5 dots wide)
    clear rows bottom - cell .. bottom; if level >= 0: fill bottom - level * cell / 127 .. bottom and the peak row
    bottom - peak * cell / 127 (rectangles 0x273734 / 0x2736e4, which set the LCD dirty word)
Every bar sits in one frame-buffer byte (x = 49 + 6k: dots 1-5 of byte 8 + k); the rectangle code's masks for a span
that reaches the byte's end cover its two unused low bits as well (0x7f), so the replacement writes one byte per row
with 0x7f: row positions and the level -> pixels conversion come from tables. A 64-part refresh drew 64 bars
through 192 rectangle calls and 256 divisions (about 120,000 of its 210,000 states).

The first six instructions of 0x2882bc become a jump to the stub (the address built from the free pool word
0x288312, which no instruction reads). Levels above 127, peaks outside 0-127 and views above 3 go to the original
code (the stub replays the six instructions and continues at 0x2882c8). R8-R14, MACH and MACL are untouched.

    local/venv/bin/python tools/custom/sc8850_allmeter.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
ENTRY, CONTINUE, POOL_WORD = 0x2882bc, 0x2882c8, 0x288312
ORIG_HEAD = bytes.fromhex('2fe6e77fd31b2fd62fc66d53')
VIEW_TABLE_LIT = 0x278018
STUB = 0x2b6680
TABLES = 0x2b6a00
VIEW, FB, DIRTY = 0x105ffd4, 0x10549f0, 0x105eeec
ROWS = (1, 2, 2, 4)
LO, HI, SUB = (0, 0, 32, 0), (16, 32, 64, 64), (0, 0, 32, 0)


def cell(v):
    return (33 - ROWS[v]) // ROWS[v]


def tables():
    """+0 lo[4] +4 hi[4] +8 sub[4] +12 cell+1[4] +16 bottom[v*4+row] +32 px[v*128+level]."""
    t = bytes(LO) + bytes(HI) + bytes(SUB) + bytes(cell(v) + 1 for v in range(4))
    t += bytes(47 - (cell(v) + 1) * r if r < ROWS[v] else 0 for v in range(4) for r in range(4))
    t += bytes(level * cell(v) // 127 for v in range(4) for level in range(128))
    return t


def stub():
    a = Asm(STUB)
    # checks first: nothing is modified until the fast path is certain
    a.w += [0x655f, 0x666f]                 # exts.w r5,r5 ; exts.w r6,r6
    a.w += [0xe07f, 0x3507]                 # mov #127,r0 ; cmp/gt r0,r5        level > 127
    a.br(0x89, 'orig')
    a.w += [0x3606]                         # cmp/hi r0,r6                       peak > 127 or < 0
    a.br(0x89, 'orig')
    a.lit(1, VIEW)
    a.w += [0x6011, 0x600d, 0xe103, 0x3016]  # mov.w @r1,r0 ; extu.w r0,r0 ; mov #3,r1 ; cmp/hi r1,r0
    a.br(0x89, 'orig')
    a.w += [0x6703, 0x644f]                 # mov r0,r7 (view) ; exts.w r4,r4 (part)
    a.lit(3, TABLES)
    a.w += [0x013c, 0x611c, 0x3413]         # lo[v] ; cmp/ge r1,r4
    a.br(0x8b, 'ret')                       # part < lo: nothing drawn
    a.w += [0x7304, 0x013c, 0x611c, 0x3413]  # hi[v] ; cmp/ge r1,r4
    a.br(0x89, 'ret')                       # part >= hi: nothing drawn
    a.w += [0x7304, 0x013c, 0x611c, 0x3418]  # sub[v] ; sub r1,r4                q
    a.w += [0x7304, 0x023c, 0x622c]         # r2 = cell[v] + 1                  rows to clear
    a.w += [0x7304,                         # r3 = bottom table
            0x6143, 0x4109, 0x4109,         # r1 = q >> 4                       row
            0x6073, 0x4008, 0x301c,         # r0 = v * 4 + row
            0x013c, 0x611c]                 # r1 = bottom row
    a.w += [0x6013, 0x4008, 0x6303, 0x4300, 0x4308,   # r0 = 4b ; r3 = 32b
            0x3308, 0x3318,                 # r3 = 27b
            0x6043, 0xc90f, 0x7008, 0x330c]  # r3 += 8 + (q & 15)
    a.lit(1, FB)
    a.w += [0x313c]                         # r1 = bottom byte
    a.lit(3, TABLES + 32)
    a.w += [0x6073, 0x4018, 0x4001, 0x330c]  # r3 += v << 7                     pixel table of the view
    a.w += [0x4511]                         # cmp/pz r5
    a.br(0x8b, 'nolevel')
    a.w += [0x6053, 0x053c, 0x655c, 0x7501]  # r5 = px[level] + 1                rows to fill
    a.br(0xa0, 'peak')
    a.w += [0x0009]
    a.label('nolevel')
    a.w += [0xe500]                         # r5 = 0
    a.label('peak')
    a.w += [0x6063, 0x063c, 0x666c,         # r6 = px[peak]
            0x6713, 0xe080]                 # r7 = bottom byte ; r0 = ~0x7f
    a.label('clr')
    a.w += [0x6410, 0x2409, 0x2140, 0x71e5, 0x4210]   # *r1 &= r0 ; r1 -= 27 ; dt r2
    a.br(0x8b, 'clr')
    a.w += [0x2558]                         # tst r5,r5
    a.br(0x89, 'done')                      # level < 0: the cell stays clear
    a.w += [0xe07f, 0x6173]                 # r0 = 0x7f ; r1 = bottom byte
    a.label('fill')
    a.w += [0x6410, 0x240b, 0x2140, 0x71e5, 0x4510]   # *r1 |= r0 ; r1 -= 27 ; dt r5
    a.br(0x8b, 'fill')
    a.w += [0x6463, 0x4408, 0x6143, 0x4100, 0x4108,   # r1 = 32 px(peak), r4 = 4 px(peak)
            0x3148, 0x3168,                 # r1 = 27 px(peak)
            0x6473, 0x3418,                 # r4 = bottom byte - r1
            0x6140, 0x210b, 0x2410]         # *r4 |= 0x7f                       peak row
    a.label('done')
    a.lit(1, DIRTY)
    a.w += [0xe001, 0x2101]                 # LCD dirty
    a.label('ret')
    a.w += [0x000b, 0x0009]                 # rts ; nop
    a.label('orig')                         # replay the six replaced instructions, continue at 0x2882c8
    a.w += [0x2fe6, 0xe77f]                 # mov.l r14,@-r15 ; mov #127,r7
    a.lit(3, VIEW_TABLE_LIT)
    a.w += [0x2fd6, 0x2fc6, 0x6d53]         # mov.l r13,@-r15 ; mov.l r12,@-r15 ; mov r5,r13
    a.lit(0, CONTINUE)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    return a.finish()


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    assert rd(ENTRY, 12) == ORIG_HEAD, rd(ENTRY, 12).hex()
    assert rd(POOL_WORD, 2) == b'\xff\xff'
    assert rd(0x288330, 4) == VIEW_TABLE_LIT.to_bytes(4, 'big') and rd(VIEW_TABLE_LIT, 8) == bytes.fromhex('0001000200020004')
    disp = (POOL_WORD - (ENTRY + 4)) // 2
    hook = [0x9100 | disp, 0xe02b, 0x4028, 0x310c, 0x412b, 0x0009]   # mov.w @(pool),r1 ; mov #0x2b,r0 ; shll16 r0 ; add r0,r1 ; jmp @r1 ; nop
    code, t = stub(), tables()
    assert STUB + len(code) <= TABLES and STUB >> 16 == 0x2b and (STUB & 0xffff) < 0x8000
    return [(STUB - BASE, code), (TABLES - BASE, t), (POOL_WORD - BASE, (STUB & 0xffff).to_bytes(2, 'big')),
            (ENTRY - BASE, b''.join(x.to_bytes(2, 'big') for x in hook))]


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
