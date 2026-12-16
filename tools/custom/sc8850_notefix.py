#!/usr/bin/env python3
"""Fix for the voice-stealing hang (bug #30, round 65): a part whose current note dangles after a steal.

The firmware keeps, per part slot (0x450 B, base *(0x1052850)), a list of sounding notes (+0x254 newest ... +0x258
oldest, links +16 / +20) and a "current note" pointer at +0x26c: the note with the lowest key (0x654e; ties go to the
newer note). When a note is freed (internal ROM 0x66c4, from the voice free 0x65e4) and it was the current one, 0x66c4
picks the lowest-key note left: `mov #127,r5` ... `cmp/ge r5,key ; bt skip` - so a note with key 127 can never be
picked, and if only key-127 notes remain, +0x26c keeps pointing at the freed note. The node is recycled for another
part's note, freed again ... and the voice stealer 0x7258, when nothing polite is left to steal, kills the current
note's voices from its tail pointer +4 without a null check (0x73cc-0x73fe): with a freed node that is kill(NULL):
0xf534 takes internal ROM byte 0 as the voice number, 0x65e4 pushes NULL onto the voice free list, the next pops walk
the internal ROM as if it were voice structures, and the SH ends in one of the list / readback loops with interrupts
masked - the module freezes (black MIDI with key-127 notes; SC8850_Analysis docs/解析記録.md 第 65 回).

The internal ROM cannot change, but 0x7258 reaches that fallback only right after calling the candidate search
through the flash tables 0x200400 / 0x20040c / 0x200418 (3 entries each, by slot type; all entries of a table hold the
same internal ROM function 0x74aa / 0x756e / 0x7808) with r4 = the slot. The tables are redirected to three stubs that
first repair the slot's current note - a pointer to a freed node (tail voice +4 = 0) or to a note owned by another
slot (+12 != slot) is replaced by the lowest-key note of the slot's own list, key 127 included, or 0 when the list is
empty - and then jump to the stock function. A current note of 0 makes 0x7258 skip the fallback (0x73d0), a repaired
one makes it steal a live note of the right part. Normal songs never hit the repair (identical XP writes).

    local/venv/bin/python tools/custom/sc8850_notefix.py            (prints the patch as xptrace progpatch lines)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
STUB = 0x2d6000                              # free program flash (bitmapfx 0x2d2000-, usbfast 0x2d5000-)
TABLES = {0x200400: 0x74aa, 0x20040c: 0x756e, 0x200418: 0x7808}   # table -> the stock function in all 3 entries
SLOT_CURRENT, SLOT_NEWEST = 0x26c, 0x254
NOTE_TAIL, NOTE_OWNER, NOTE_NEXT, NOTE_KEY = 4, 12, 16, 30

SRC = """
; 2026-10-21: one straight block per entry, the common case with no taken branch (a taken bt / bf costs a fetch line
; on this CPU) and no bra: the stub runs about 150 times a note while stealing (0x7258's candidate search per slot)
e0:     mov.l   #0x74aa,r3
        mov.w   #0x26c,r0           ; r4 = slot: its current note
        mov.l   @(r0,r4),r1
        tst     r1,r1
        bt      go0
        mov.l   @(12,r1),r2         ; owned by this slot ...
        cmp/eq  r4,r2
        bf      resel
        mov.l   @(4,r1),r2          ; ... and still holding voices: nothing to do
        tst     r2,r2
        bt      resel
go0:    jmp     @r3
        nop
e1:     mov.l   #0x756e,r3
        mov.w   #0x26c,r0
        mov.l   @(r0,r4),r1
        tst     r1,r1
        bt      go1
        mov.l   @(12,r1),r2
        cmp/eq  r4,r2
        bf      resel
        mov.l   @(4,r1),r2
        tst     r2,r2
        bt      resel
go1:    jmp     @r3
        nop
e2:     mov.l   #0x7808,r3
        mov.w   #0x26c,r0
        mov.l   @(r0,r4),r1
        tst     r1,r1
        bt      go2
        mov.l   @(12,r1),r2
        cmp/eq  r4,r2
        bf      resel
        mov.l   @(4,r1),r2
        tst     r2,r2
        bt      resel
go2:    jmp     @r3
        nop
resel:  mov.w   #0x254,r0           ; the lowest key of the slot's notes (key 127 included), or none
        mov.l   @(r0,r4),r1
        mov     #0,r2
        mov.w   #128,r6
loop:   tst     r1,r1
        bt      store
        mov     #30,r0
        mov.b   @(r0,r1),r0
        cmp/ge  r6,r0
        bt      next
        mov     r0,r6
        mov     r1,r2
next:   mov.l   @(16,r1),r1
        bra     loop
        nop
store:  mov.w   #0x26c,r0
        mov.l   r2,@(r0,r4)
        jmp     @r3
        nop
"""


def stub():
    code, labels = SA.assemble(STUB, SRC)
    return code, labels


def image_patches(img=None):
    code, labels = stub()
    out = [(STUB - BASE, code)]
    entries = [labels['e0'], labels['e1'], labels['e2']]
    for (table, fn), entry in zip(sorted(TABLES.items()), entries):
        if img is not None:
            assert img[table - BASE:table - BASE + 12] == fn.to_bytes(4, 'big') * 3, f'table {table:x} changed'
        out.append((table - BASE, entry.to_bytes(4, 'big') * 3))
    return out


if __name__ == '__main__':
    for off, data in image_patches():
        print(f'progpatch {BASE + off:x} ' + ' '.join(f'{b:02x}' for b in data))
