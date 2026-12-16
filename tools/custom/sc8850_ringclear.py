#!/usr/bin/env python3
"""Fix for bug #38 (round 91): an EFX change starts the new program on the LSP ring the previous effect left.

The EFX change runs through the step table 0x226e20 (one step per tick of 0x270144): 1 mutes the framework's output
words, 3 loads program 1 (the stock ERAM-clearing program: ERAM is zeroed during the change, on the hardware too), 5
(0x2701f8) loads the type's program and its parameters (0x270470 -> the loader 0x271088), 6 unmutes. Nothing ever
writes the ring (LSP host 0x00-0x7f): the new program starts from the previous effect's (and program 1's) cell values -
a burst at the change, and stuck DC / limit cycles that depend on what played before (round 89-90).

Step 5's table entry is pointed at a stub: stop the LSP (config 0x1001, the stock 0x2712b0), write 0 to the 128 ring
words (the host port as the stock 0x2711f8 writes it, interrupts masked per word), run the stock step 5 (program and
parameters written while stopped), start again (config 0x0001) and return step 5's result. The output is still muted
then (step 6 unmutes three ticks later).

Not in the build (round 91): the emulator shows the ring written on every change, but no change in the sound - all 65 types
-> Distortion give the same output with and without it (Build 0057 and the stock image), and the ring 2 s after a change
is the same whatever played before (the program overwrites what it reads, or settles to the same values with no input).
ERAM is already cleared by the stock step 3 (program 1, checked on the hardware). Kept as the record of #38.

    local/venv/bin/python tools/custom/sc8850_ringclear.py            (prints the patch as xptrace progpatch lines)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
STUB = 0x2d7000                              # free program flash (notefix 0x2d6000-, xgbridge 0x2d8000-)
STEP5_ENTRY, STEP5 = 0x226e20 + 5 * 4, 0x2701f8
LSP_CONFIG = 0x2712b0                        # r4 = config word (0x1001 stop, 0x0001 run)

SRC = """
step5:  sts.l   pr,@-r15
        mov.l   #LSP_CONFIG,r1
        mov.w   #0x1001,r4
        jsr     @r1
        nop
        mov.l   #0x5c0000,r6        ; the LSP host port
        mov     #0,r5               ; ring address
        mov.w   #0x80,r3
rz_l:   mov.w   #4000,r7            ; ready: bit 0 of +3 clear (bounded)
rz_w:   mov.b   @(3,r6),r0
        tst     #1,r0
        bt      rz_go
        dt      r7
        bf      rz_w
rz_go:  stc     sr,r2
        mov     r2,r0
        or      #0xf0,r0
        ldc     r0,sr
        mov     #0,r0
        mov.b   r0,@(4,r6)
        mov.b   r0,@(3,r6)
        mov.b   r0,@(2,r6)
        mov.b   r0,@(1,r6)
        mov     r5,r0
        mov.b   r0,@(0,r6)          ; the low address byte commits
        ldc     r2,sr
        add     #1,r5
        cmp/hs  r3,r5
        bf      rz_l
        mov.l   #STEP5,r1           ; the stock step 5: the type's program and parameters
        jsr     @r1
        nop
        mov.l   r0,@-r15
        mov.l   #LSP_CONFIG,r1
        jsr     @r1
        mov     #1,r4
        mov.l   @r15+,r0
        lds.l   @r15+,pr
        rts
        nop
"""


def stub():
    return SA.assemble(STUB, SRC.replace('LSP_CONFIG', hex(LSP_CONFIG)).replace('#STEP5', '#' + hex(STEP5)))


def image_patches(img=None):
    code, labels = stub()
    if img is not None:
        assert img[STEP5_ENTRY - BASE:STEP5_ENTRY - BASE + 4] == STEP5.to_bytes(4, 'big'), 'step table changed'
        assert all(b == 0xff for b in img[STUB - BASE:STUB - BASE + len(code)]), 'stub area not free'
    return [(STUB - BASE, code), (STEP5_ENTRY - BASE, labels['step5'].to_bytes(4, 'big'))]


if __name__ == '__main__':
    for off, data in image_patches():
        print(f'progpatch {BASE + off:x} ' + ' '.join(f'{b:02x}' for b in data))
