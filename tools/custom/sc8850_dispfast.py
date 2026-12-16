#!/usr/bin/env python3
"""Lighter play-screen refresh: the 20 Hz meter refresh 0x293cd2 reads, for each of the 16 shown parts, the
parameters 202 (40 1x 08 area, a part flag) and 322 (40 4x 19) through the checked parameter read 0x296d0a
(value 0x296d52 + range 0x297ce4 + error popup check): 640 checked reads a second, about 1,500 states each even
after tools/custom/sc8850_fastparam.py, only to decide whether a part's meter is shown.

Both are plain fields of the part structure (base *(0x1052850), 0x450 per part, the GS block order: SubNum n
of each 16 maps to part n+1 for n < 9, 0 for n = 9, n for n >= 10):
  202 = bit 1 of byte +0x39e (0 / 1)      322 = byte +0x417
The ALL screen (PART< + PART> together; 16-A / 32-AB / 32-CD / 64PART) does the same in 0x287e24 for up to 64
parts: 128 checked reads, about 14 ms per refresh, so its LCD only changed about 5 times a second.
The function pointer both refreshes call (R9, literals 0x293dd8 and 0x287f10 = 0x296d0a) goes to a stub that returns these two
directly and hands every other parameter (900, the current part) to 0x296d0a. A 322 byte of 0x80 or more (out of
the 0-127 range, impossible in practice) also goes to 0x296d0a, so the internal-error check stays the same.

    local/venv/bin/python tools/custom/sc8850_dispfast.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
STUB = 0x2b5300
PART_MAP = 0x2b53c0             # 16 bytes: SubNum % 16 -> part structure index within the block
LITERALS, ORIGINAL = (0x293dd8, 0x287f10), 0x296d0a   # play screen 0x293cd2, ALL screen (16 / 32 / 64 parts) 0x287e24
PART_BASE_PTR = 0x1052850
PID_FLAG, PID_BYTE = 202, 322
OFF_FLAG, OFF_BYTE = 0x39e, 0x417


def stub():
    a = Asm(STUB)
    a.lit(1, PID_FLAG)
    a.w += [0x3410]                         # cmp/eq r1,r4
    a.br(0x89, 'p202')
    a.lit(1, PID_BYTE)
    a.w += [0x3410]
    a.br(0x89, 'p322')
    a.label('orig')
    a.lit(1, ORIGINAL)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop

    def part_ptr():                         # r2 = part structure of SubNum r5
        a.w += [0x6053, 0xc90f]             # mov r5,r0 ; and #15,r0
        a.lit(1, PART_MAP)
        a.w += [0x001c,                     # mov.b @(r0,r1),r0
                0x6253, 0xe1f0, 0x2219,     # mov r5,r2 ; mov #-16,r1 ; and r1,r2
                0x302c,                     # add r2,r0           (index)
                0x6103, 0x4108, 0x4108,     # mov r0,r1 ; shll2 r1 ; shll2 r1      (x16)
                0x6213, 0x4208,             # mov r1,r2 ; shll2 r2                 (x64)
                0x6323, 0x4308, 0x4308,     # mov r2,r3 ; shll2 r3 ; shll2 r3      (x1024)
                0x321c, 0x323c]             # add r1,r2 ; add r3,r2                (x1104 = 0x450)
        a.lit(1, PART_BASE_PTR)
        a.w += [0x6112, 0x321c]             # mov.l @r1,r1 ; add r1,r2
    a.label('p202')
    part_ptr()
    a.lit(0, OFF_FLAG)
    a.w += [0x002c, 0x4001, 0xc901,         # mov.b @(r0,r2),r0 ; shlr r0 ; and #1,r0
            0x000b, 0x0009]                 # rts ; nop
    a.label('p322')
    part_ptr()
    a.lit(0, OFF_BYTE)
    a.w += [0x002c, 0xc880]                 # mov.b @(r0,r2),r0 ; tst #0x80,r0
    a.br(0x8b, 'orig')                      # bf orig (>= 0x80: the checked read)
    a.w += [0x000b, 0x600c]                 # rts ; extu.b r0,r0
    return a.finish()


def image_patches():
    code = stub()
    assert STUB + len(code) <= PART_MAP
    pm = bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 10, 11, 12, 13, 14, 15])
    return [(STUB - BASE, code), (PART_MAP - BASE, pm)] + [(lit - BASE, STUB.to_bytes(4, 'big')) for lit in LITERALS]


def script_lines():
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches()]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
