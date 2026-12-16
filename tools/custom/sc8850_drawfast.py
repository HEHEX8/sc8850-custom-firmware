#!/usr/bin/env python3
"""Faster LCD drawing primitives: the frame buffer (0x10549f0) packs 6 dots per byte (27 bytes per dot row), so
every point, span and character the firmware draws first splits its x into x / 6 and x % 6 with the internal-ROM
32-step signed divide (0x4a4, quotient) and remainder (0x650) routines, about 125 states each; a meter bar of
n rows costs 2n of them. In a 64-part ALL-screen refresh they were 35 % of the time.

The literal-pool slots of the drawing routines (0x273000-0x274000) that point at 0x650 / 0x4a4 go to two
stubs that answer from 256-byte tables when the divisor (R0) is 6 and the dividend (R1) is 0-255, and jump to the
internal-ROM routine otherwise (same registers: R0 result, R2 kept).

    local/venv/bin/python tools/custom/sc8850_drawfast.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
MOD_STUB = 0x2b5400
DIV_STUB = 0x2b5440
MOD_TABLE = 0x2b5500            # x % 6 for x = 0..255
DIV_TABLE = 0x2b5600            # x // 6
ROM_MOD, ROM_DIV = 0x650, 0x4a4
REGION = (0x273000, 0x274400)


def stub(org, table, original):
    a = Asm(org)
    a.w += [0x8806]                         # cmp/eq #6,r0
    a.br(0x8b, 'orig')                      # bf orig
    a.w += [0x2f26, 0x6213, 0x4219, 0x2228]  # push r2 ; mov r1,r2 ; shlr8 r2 ; tst r2,r2
    a.br(0x8b, 'orig_pop')                  # bf orig_pop (r1 outside 0-255)
    a.lit(2, table)
    a.w += [0x6013, 0x002c, 0x600c,         # mov r1,r0 ; mov.b @(r0,r2),r0 ; extu.b r0,r0
            0x000b, 0x62f6]                 # rts ; pop r2
    a.label('orig_pop')
    a.w += [0x62f6]                         # pop r2
    a.label('orig')
    a.w += [0x2f26]                         # push r2
    a.lit(2, original)
    a.w += [0x422b, 0x62f6]                 # jmp @r2 ; pop r2 (delay slot; the target is already taken)
    return a.finish()


def literal_slots(img):
    out = []
    for i in range(REGION[0] - BASE, REGION[1] - BASE, 4):
        v = int.from_bytes(img[i:i + 4], 'big')
        if v in (ROM_MOD, ROM_DIV):
            out.append((BASE + i, v))
    return out


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    out = [(MOD_STUB - BASE, stub(MOD_STUB, MOD_TABLE, ROM_MOD)),
           (DIV_STUB - BASE, stub(DIV_STUB, DIV_TABLE, ROM_DIV)),
           (MOD_TABLE - BASE, bytes(x % 6 for x in range(256))),
           (DIV_TABLE - BASE, bytes(x // 6 for x in range(256)))]
    for slot, v in literal_slots(img):
        out.append((slot - BASE, (MOD_STUB if v == ROM_MOD else DIV_STUB).to_bytes(4, 'big')))
    assert MOD_STUB + len(out[0][1]) <= DIV_STUB and DIV_STUB + len(out[1][1]) <= MOD_TABLE
    return out


def script_lines():
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches()]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
