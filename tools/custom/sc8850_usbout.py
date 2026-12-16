#!/usr/bin/env python3
"""Cheaper USB-MIDI output on the SH (round 94): fewer states per USB-MIDI packet the module sends at its USB port,
the output counterpart of tools/custom/sc8850_usbfast.py.

Stock path (per packet, after SCRX has moved it from queue 2 to queue 5's output ring):
  the USB0 task 0x2761fc on flag 0x1000 takes a packet with 0x25a8d8(buf, 5) into its frame (SP+20, the time of the take
  at SP+12) and calls 0x275e7c(buf), which writes ONE byte to the sub-MCU mailbox (the first through 0x540001, A0 = 1, the
  others through 0x540000; state 0x105cbd4 = the next byte, 0-3) when IBF (bit 1 of 0x540001) is clear, and returns 1
  after the fourth. Every byte: the mailbox interrupt (gate-array source 0, handler 0x275fde: R0-R7 + PR saved, RTOS 0x29ec
  sets flag 0x1000 of USB0's TCB 0xfffff088), the task's wait 0x28c0 returns, and it calls 0x275e7c again (not ready:
  through the 100 ms check against SP+12). About 2,400 states a packet in the USB0 task and the interrupt (emulator).
Changed (flash TX_STUB-, DRAM not used):
  TX   the literal 0x2763f4 (0x275e7c, used only by those two calls) -> a loop with interrupts masked to level 7 (as
       usbfast's drain loop): each byte is written as 0x275e7c writes it, after polling IBF up to SPIN times; after the
       fourth byte it opens interrupts for a moment, takes the next packet itself from queue 5's output ring (0x25a8d8
       inlined, the time of the take written to SP+12 as the task does) and goes on, up to BUDGET packets, then returns 1
       (ready, as after a packet).
       Queue empty: returns 1. IBF still set after SPIN polls: returns 0 with the state kept, and the stock path goes on
       on the next interrupt, as after any byte.
  IRQ  the handler literal 0x275ef4 (registered by 0x275e04 for gate-array source 0) -> returns at once when USB0's flag
       0x1000 is already pending (the RTOS call would change nothing); otherwise the stock handler.
  SCRX the consumer-flag call of 0x25a954 (literal 0x25aa00, usbfast's FLAG_STUB) -> on SCRX's stack, USB0's 0x1000 for a
       packet moved into queue 5's output ring is only counted (byte DEFER); the flag goes up at the 16th, or before SCRX's
       wait 0x28c0 (literal 0x25a6c4) when any are counted. The USB task then wakes once for a reply SCRX moved in one go
       instead of once a packet. Posts from other tasks are flagged at once. (Round 95.)
On the module IBF clears about 170 states after a write (round 75, measured), so the polls replace the interrupt and
the task switch of each byte by a short wait.

    local/venv/bin/python tools/custom/sc8850_usbout.py      (prints the progpatch lines)
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2d5300, 0x2d5600             # free program flash after usbfast's stubs (0x2d5000-0x2d5260)
SPIN = 32                                   # IBF polls before a byte is left to the interrupt
BUDGET = 32                                 # packets one call sends at most before it lets the task wait again
TX_LITERAL, STOCK_TX = 0x2763f4, 0x275e7c
IRQ_LITERAL, STOCK_IRQ = 0x275ef4, 0x275fde
MBI, STATE, MS, USB0_TCB, QTABLE = 0x540000, 0x105cbd4, 0xfffff004, 0xfffff088, 0x105334c
FLAG_LITERAL, SCRX_WAIT_LITERAL, SCRX_WAIT = 0x25aa00, 0x25a6c4, 0x28c0
SCRX_LO, SCRX_HI = 0x107f400, 0x107f600       # SCRX's stack (task table 0x201008 entry 3, as the modules have set it)
USB0_BIT, DEFER, DEFER_MAX = 0x1000, 0x1063b40, 16   # DEFER: packets SCRX moved since the USB0 flag (a byte, DRAM free)

SRC = '''
; ---- in place of 0x275e7c(r4 = the packet buffer in USB0's frame): r0 = 1 ready / 0 a byte waits for the interrupt
tx:         mov     #BUDGET,r3
tx_m:       mov.l   #MBI,r5
            mov.l   #STATE,r6
            stc     sr,r7
            mov     r7,r0
            or      #0x70,r0
            ldc     r0,sr
tx_b:       mov     #SPIN,r1
tx_w:       mov.b   @(1,r5),r0
            tst     #2,r0
            bt      tx_go
            dt      r1
            bf      tx_w
            ldc     r7,sr               ; IBF still set: the interrupt goes on from here, as stock
            rts
            mov     #0,r0
tx_go:      mov.l   @r6,r0
            cmp/eq  #0,r0
            bf      tx_n
            mov.b   @r4,r0              ; the first byte through A0 = 1
            mov.b   r0,@(1,r5)
            mov     #1,r0
            bra     tx_b
            mov.l   r0,@r6
tx_n:       mov     r0,r2
            mov.b   @(r0,r4),r0
            mov.b   r0,@r5
            add     #1,r2
            mov     r2,r0
            cmp/eq  #4,r0
            bt      tx_done
            bra     tx_b
            mov.l   r0,@r6
tx_done:    mov     #0,r0
            mov.l   r0,@r6
            ldc     r7,sr               ; a window for the other interrupts between packets
            dt      r3
            bt      tx_empty
            mov.l   #QTABLE,r1          ; the next packet from queue 5's output ring (0x25a8d8 inlined): buffer +12,
            mov.l   @r1,r1              ; read +16, write +18, size +20
            mov.w   #520,r0
            add     r0,r1
            stc     sr,r7
            mov     r7,r0
            or      #0x70,r0
            ldc     r0,sr
            mov.w   @(16,r1),r0
            extu.w  r0,r2
            mov.w   @(18,r1),r0
            extu.w  r0,r0
            cmp/eq  r0,r2
            bt      tx_ret
            mov     r2,r0
            shll2   r0
            mov.l   @(12,r1),r6
            mov.l   @(r0,r6),r0
            mov.l   r0,@r4
            add     #1,r2
            mov.w   @(20,r1),r0
            extu.w  r0,r0
            cmp/eq  r0,r2
            bf      tx_rd
            mov     #0,r2
tx_rd:      mov     r2,r0
            mov.w   r0,@(16,r1)
            mov.l   #MS,r1              ; the time of the take, for the task's 100 ms check (SP+12 = buffer - 8)
            mov.l   @r1,r1
            mov     r4,r2
            add     #-8,r2
            mov.l   r1,@r2
            mov.l   #STATE,r6
            bra     tx_b
            nop
tx_ret:     ldc     r7,sr
tx_empty:   rts
            mov     #1,r0
            .pool

; ---- gate-array source 0 (the mailbox wants a byte): nothing to do when USB0's flag 0x1000 is pending already
irq:        mov.l   r0,@-r15
            mov.l   r1,@-r15
            mov.l   #USB0_TCB,r1
            mov.w   @r1,r0
            shlr8   r0
            tst     #0x10,r0
            bt      irq_stock
            mov.l   @r15+,r1
            mov.l   @r15+,r0
            rte
            nop
irq_stock:  mov.l   @r15+,r1
            mov.l   #STOCK_IRQ,r0
            jmp     @r0
            mov.l   @r15+,r0
            .pool

; ---- in place of 0x2942 for the consumer flags of 0x25a954 (literal 0x25aa00, usbfast's FLAG_STUB): SCRX moving a packet
;      into queue 5's output ring (USB0, 0x1000) only counts it; the flag goes up after DEFER_MAX of them or when SCRX
;      waits again (swait), so the USB task wakes once for what SCRX moved in one go
flg:        mov.l   #USB0_TCB,r0
            cmp/eq  r0,r4
            bf      fl_go
            mov.w   #USB0_BIT,r0
            cmp/eq  r0,r5
            bf      fl_go
            mov.l   #SCRX_LO,r0         ; on SCRX's stack only (another task's post is flagged at once)
            cmp/hi  r0,r15
            bf      fl_go
            mov.l   #SCRX_HI,r0
            cmp/hs  r15,r0
            bf      fl_go
            mov.l   #DEFER,r1
            mov.b   @r1,r0
            add     #1,r0
            cmp/eq  #DEFER_MAX,r0
            bt      fl_now
            rts
            mov.b   r0,@r1
fl_now:     mov     #0,r0
            mov.b   r0,@r1
fl_go:      mov.l   #FLAG_FN,r0
            jmp     @r0
            nop
            .pool

; ---- SCRX's wait 0x28c0(r4 = 0x7e00) (literal 0x25a6c4): the deferred USB0 flag first
swait:      mov.l   #DEFER,r1
            mov.b   @r1,r0
            tst     r0,r0
            bt      sw_go
            mov     #0,r0
            mov.b   r0,@r1
            sts.l   pr,@-r15
            mov.l   r4,@-r15
            mov.l   #USB0_TCB,r4
            mov.w   #USB0_BIT,r5
            mov.l   #FLAG_FN,r0
            jsr     @r0
            nop
            mov.l   @r15+,r4
            lds.l   @r15+,pr
sw_go:      mov.l   #SCRX_WAIT,r0
            jmp     @r0
            nop
            .pool
'''


def build():
    names = globals()
    code, labels = SA.assemble(ORG, re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(names[m.group(1)]), SRC))
    assert ORG + len(code) <= LIMIT
    return code, labels


FLAG_FN = None       # what 0x25a954's flag literal holds before this module (usbfast's FLAG_STUB, or 0x2942)


def image_patches(img=None):
    """img: with usbfast already applied (its FLAG_STUB in the flag literal, which this chains to)."""
    global FLAG_FN
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd32 = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
    assert rd32(TX_LITERAL) == STOCK_TX and rd32(IRQ_LITERAL) == STOCK_IRQ, 'hooked literals moved'
    assert rd32(SCRX_WAIT_LITERAL) == SCRX_WAIT
    FLAG_FN = rd32(FLAG_LITERAL)
    assert FLAG_FN == 0x2942 or 0x2b4000 <= FLAG_FN < 0x2e0000, hex(FLAG_FN)
    code, labels = build()
    assert all(b == 0xff for b in img[ORG - BASE:ORG - BASE + len(code)]), 'usbout area not free'
    return [(ORG - BASE, code), (TX_LITERAL - BASE, labels['tx'].to_bytes(4, 'big')),
            (IRQ_LITERAL - BASE, labels['irq'].to_bytes(4, 'big')), (FLAG_LITERAL - BASE, labels['flg'].to_bytes(4, 'big')),
            (SCRX_WAIT_LITERAL - BASE, labels['swait'].to_bytes(4, 'big'))]


if __name__ == '__main__':
    import sc8850_fastparam as FP
    import sc8850_usbfast as UF
    img = bytearray(FP.rom())
    for off, data in UF.image_patches(bytes(img)):
        img[off:off + len(data)] = data
    for off, data in image_patches(bytes(img)):
        for k in range(0, len(data), 64):
            print(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
