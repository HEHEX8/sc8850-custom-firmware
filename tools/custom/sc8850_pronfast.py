#!/usr/bin/env python3
"""PRON's note-on request handling without the pointless copies (note-on latency).

The internal-ROM routine 0x97c0 (called from flash 0x2070c4 for every pending note-on request) copies the whole request
slot, 0x450 = 1104 B, into the work area 0x10006f4 with interrupts masked, then processes the request's partial entries
through 0x98bc / 0x9946 (which copy 68 B of the first voice into 0x10006b0 with the byte copy 0x840 and hand it to each
linked voice, again with 0x840). Measured over the coverage workloads and nine ROM songs (tools/firmware/sc8850_workarea.py
variant, local/analysis/pron_workarea.json): of the 1104 B the ROM reads only the count word at +0x220 and the pointer at
+0x268 (both by 0x97c0 itself) and writes nothing; 0x10006b0 is never read or written except by the copies. Under
load the 1104 B copy was 1.0 ms of a 2.3 ms note-on (several requests queue up).

0x97c0-0x9b74 (0x97c0, 0x98bc, 0x9946, 0x99e4, 0x9af4 and their pools; the BSRs stay inside) is relocated into free
flash with two literals replaced: 0x780 (the 1104 B copy) -> a copy of just those two values, 0x840 (the 68 B byte copy)
-> a long copy through the ROM's unrolled entry when both ends are 4-aligned (the voices are), else 0x840. The flash
caller's literal 0x2071b8 points at the clone. The clone runs from flash (slower fetches, about +0.07 ms a note) but
saves the copies (about -0.25 ms a note at idle, more under load).

    local/venv/bin/python tools/custom/sc8850_pronfast.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sc8850_servram as SR  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
CLONE = 0x2d1000
COPY2 = 0x2d0f00
COPY68L = 0x2d0f40
BLOCK = (0x97c0, 0x9b74, [(0x97c0, 0x98ac), (0x98bc, 0x99d0), (0x99e4, 0x9ad8), (0x9af4, 0x9b62)])
LIT_COPY1104, LIT_COPY68 = 0x98b8, 0x99dc
CALLER_LITERAL, ORIGINAL = 0x2071b8, 0x97c0
WORK, COUNT_OFF, PTR_OFF = 0x10006f4, 0x220, 0x268


def irom():
    return open(os.path.join(paths.ROMS, 'sc8850_boot.bin'), 'rb').read()


def copy2():
    """In place of 0x780(r0 = 1104, r1 = work area, r2 = request): the count word and the pointer only."""
    a = Asm(COPY2)
    a.lit(0, COUNT_OFF)
    a.w += [0x032d, 0x0135]                 # mov.w @(r0,r2),r3 ; mov.w r3,@(r0,r1)
    a.lit(0, PTR_OFF)
    a.w += [0x032e, 0x0136]                 # mov.l @(r0,r2),r3 ; mov.l r3,@(r0,r1)
    a.w += [0x000b, 0x0009]
    return a.finish()


def copy68_long():
    """In place of 0x840(r0 = 68, r1 = dst, r2 = src): 16 longs through the ROM's 64 B entry and one more; byte copy
    when either end is not 4-aligned."""
    a = Asm(COPY68L)
    a.w += [0x6313, 0x232b, 0x6033, 0xc803]   # mov r1,r3 ; or r2,r3 ; mov r3,r0 ; tst #3,r0
    a.br(0x8b, 'bytes')
    a.w += [0x4f22]                         # sts.l pr,@-r15
    a.lit(3, 0x796)
    a.w += [0x430b, 0x2f36]                 # jsr @r3 ; push r3 (the entry ends with rts ; pop r3)
    a.w += [0xe040, 0x032e, 0x0136]         # mov #64,r0 ; mov.l @(r0,r2),r3 ; mov.l r3,@(r0,r1)
    a.w += [0x4f26, 0x000b, 0x0009]
    a.label('bytes')
    a.lit(3, 0x840)
    a.w += [0x432b, 0xe044]                 # jmp @r3 ; mov #68,r0
    return a.finish()


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rom = irom()
    rd = lambda a, n: int.from_bytes(rom[a:a + n], 'big')
    assert rd(LIT_COPY1104, 4) == 0x780 and rd(LIT_COPY68, 4) == 0x840
    assert int.from_bytes(img[CALLER_LITERAL - BASE:CALLER_LITERAL - BASE + 4], 'big') == ORIGINAL
    clone = SR.relocate(rom, BLOCK, CLONE, {LIT_COPY1104: COPY2, LIT_COPY68: COPY68L}, base=0)
    c2, c68 = copy2(), copy68_long()
    assert COPY2 + len(c2) <= COPY68L and COPY68L + len(c68) <= CLONE
    out = [(COPY2 - BASE, c2), (COPY68L - BASE, c68), (CLONE - BASE, clone), (CALLER_LITERAL - BASE, CLONE.to_bytes(4, 'big'))]
    for off, data in out:
        if 0x2d0000 <= off + BASE < 0x2e0000:
            assert all(b == 0xff for b in img[off:off + len(data)]), hex(off + BASE)
    return out


def script_lines(img=None):
    out = []
    for off, data in image_patches(img):
        for k in range(0, len(data), 64):
            out.append(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
    return out


if __name__ == '__main__':
    print('\n'.join(script_lines()))
