#!/usr/bin/env python3
"""Faster divisions in the ALL screen (PART< + PART> together; 16-A / 32-AB / 32-CD / 64PART meters).

The meter refresh 0x287e24 and the bar routine 0x2882bc divide through the internal ROM's 32-step signed divide
(0x4a4: R0 = R1 / R0) and remainder (0x650: R0 = R1 % R0), about 125 states each; with the divisor varying with the view
(16 parts per row, row counts, bar heights), tools/custom/sc8850_drawfast.py's x / 6 tables do not apply. In a 64-part
refresh they were 18 % of its 210,000 states.

Both literal-pool slots in 0x287000-0x2886ff go to stubs that take dividends 0-65535 and divisors 1-255 by a
reciprocal: q = (x * M[d]) >> 32 with M[d] = floor(2^32 / d) + 1 (exact for those ranges: the error is below
x / 2^32 < 1 / d), the remainder as x - q * d; anything else goes to the internal-ROM routine with the registers
untouched. Like the ROM routines they return in R0 and keep R1-R7; MACH / MACL are saved.

    local/venv/bin/python tools/custom/sc8850_divfast.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
DIV_STUB = 0x2b6580
MOD_STUB = 0x2b65e0
RECIP = 0x2b6800                # 256 longwords: M[d] (M[0], M[1] unused)
ROM_DIV, ROM_MOD = 0x4a4, 0x650
REGION = (0x287000, 0x288700)


def recip_table():
    out = b''
    for d in range(256):
        m = (1 << 32) // d + 1 if d >= 2 else 0
        out += m.to_bytes(4, 'big')
    return out


def stub(org, rem, original):
    a = Asm(org)
    a.w += [0x2f26, 0x2f36]                 # push r2 ; push r3
    # range checks: 2 <= r0 <= 255 (1 is left to the ROM: rare), 0 <= r1 <= 0xffff
    a.w += [0x6203, 0x4211]                 # mov r0,r2 ; cmp/pz r2  (r0 >= 0)
    a.br(0x8b, 'orig')                      # bf orig
    a.w += [0xe302, 0x3233]                 # mov #2,r3 ; cmp/ge r3,r2
    a.br(0x8b, 'orig')                      # bf orig
    a.w += [0x6323, 0x4319, 0x2338]         # mov r2,r3 ; shlr8 r3 ; tst r3,r3   (r0 < 256)
    a.br(0x8b, 'orig')                      # bf orig
    a.w += [0x6313, 0x4311]                 # mov r1,r3 ; cmp/pz r3
    a.br(0x8b, 'orig')                      # bf orig
    a.w += [0x4329, 0x2338]                 # shlr16 r3 ; tst r3,r3            (r1 < 65536)
    a.br(0x8b, 'orig')                      # bf orig
    # fast path
    a.w += [0x4f12, 0x4f02]                 # sts.l macl,@-r15 ; sts.l mach,@-r15
    a.w += [0x6323, 0x4308]                 # mov r2,r3 ; shll2 r3              (4 d)
    a.lit(0, RECIP)
    a.w += [0x033e,                         # mov.l @(r0,r3),r3                M[d]
            0x3135, 0x030a]                 # dmulu.l r3,r1 ; sts mach,r3      q
    if rem:
        a.w += [0x232e, 0x001a,             # mulu.w r2,r3 ; sts macl,r0       q * d
                0x6213, 0x3208, 0x6023]     # mov r1,r2 ; sub r0,r2 ; mov r2,r0   x - q d
    else:
        a.w += [0x6033]                     # mov r3,r0
    a.w += [0x4f06, 0x4f16,                 # lds.l @r15+,mach ; lds.l @r15+,macl
            0x63f6, 0x000b, 0x62f6]         # pop r3 ; rts ; pop r2
    a.label('orig')
    a.w += [0x63f6, 0x62f6]                 # pop r3 ; pop r2
    a.w += [0x2f26]                         # push r2
    a.lit(2, original)
    a.w += [0x422b, 0x62f6]                 # jmp @r2 ; pop r2 (delay slot)
    return a.finish()


def literal_slots(img):
    out = []
    for i in range(REGION[0] - BASE, REGION[1] - BASE, 4):
        v = int.from_bytes(img[i:i + 4], 'big')
        if v in (ROM_DIV, ROM_MOD):
            out.append((BASE + i, v))
    return out


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    d, m = stub(DIV_STUB, False, ROM_DIV), stub(MOD_STUB, True, ROM_MOD)
    assert DIV_STUB + len(d) <= MOD_STUB and MOD_STUB + len(m) <= 0x2b6680
    out = [(DIV_STUB - BASE, d), (MOD_STUB - BASE, m), (RECIP - BASE, recip_table())]
    for slot, v in literal_slots(img):
        out.append((slot - BASE, (DIV_STUB if v == ROM_DIV else MOD_STUB).to_bytes(4, 'big')))
    return out


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
