#!/usr/bin/env python3
"""Cheaper USB-MIDI input on the SH (round 63): fewer states per USB-MIDI packet from the module's own USB port.

Stock path, per byte from the USB sub-MCU (MBI 0x580000 data / 0x580001 status, status 0x5x = a USB-MIDI packet byte,
bit 0 = data there, bit 2 = first byte of a packet):
  gate-array interrupt 0x2040 (internal ROM) -> 0x275f98 (saves R0-R7 + PR from flash, reads the status twice, table
  0x2505b4) -> 0x275f8e -> RTOS 0x29ec (flag 0x2000 to USB0's TCB 0xfffff088, every byte, even when already set);
  the USB0 task 0x2761fc wakes, and its loop 0x27641c-0x27646a calls 0x275ecc for each byte (state word 0x105cbd0,
  4 B packet buffer at SP+0x18); a whole packet goes to queue 5 with 0x25a846 and RTOS 0x2942 sets flag 0x4000 of SCRX
  (TCB 0xfffff154), again for every packet.

Changed (flash 0x2d5000-, the main session owns 0x2d3000-0x2d3fff):
  IRQ    the handler literal 0x275eec (registered by 0x275dec for gate-array source 3) -> a lean handler: R0/R1 only,
         one status read; a packet byte whose flag 0x2000 is already pending returns at once (the RTOS call would
         change nothing: the task is either ready or blocked on another mask); otherwise R4/R5/PR and 0x29ec as stock.
         Every other status (events 0x0x: USB on / off line, 0x11) goes to the stock handler unchanged.
  LOOP   0x27641c and 0x276460 jump (through the literal 0x27647c, formerly 0x275ecc, used only by this loop) to an
         inlined drain loop: same state machine as 0x275ecc (state in RAM 0x105cbd0 written back every byte), same
         0x25a846(packet, 5), same flow control (a full queue continues in the stock retry code 0x276440). It polls the
         status SPIN more times before giving up (on the module the sub-MCU refills the mailbox a few us after a read;
         in the emulator the next byte is there at once). Flag 0x4000 to SCRX is set only when not already pending.
         Leaving, with interrupts masked and the mailbox confirmed empty, it clears USB0's pending 0x2000 (what the
         task's next wait would do on its own after one more empty pass) and goes to the stock wait 0x27623e.
  SCRX   0x25a954 (a parsed message forwarded to its consumer's queue) sets the consumer's flag through the literal
         0x25aa00 -> a stub that calls RTOS 0x2942 only when the bits are not all pending yet.
  ASGN   0x2040a0 (8 B channel event into the ring 0x1051800) copies with two longs when the source is 4-aligned
         (0x2040dc-0x2040fe: the stock slot address, then a call of the stub; bytewise as before otherwise).
The SCRX / ASGN stubs serve the DIN input as well (same results: emulator, XP writes identical). The DIN receive path
itself (SCI) is untouched. DRAM is not used.

    local/venv/bin/python tools/custom/sc8850_usbfast.py > patch.txt      (xptrace progpatch lines)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
IRQ_STUB = 0x2d5000
LOOP_STUB = 0x2d5080
END = 0x2d5200
FLAG_STUB = 0x2d5200                        # RTOS 0x2942 only when the bits are not all pending already
COPY8_STUB = 0x2d5220                       # 8 B event copy into the ASGN ring as two longs when the source is aligned
STUBS_END = 0x2d5260
SPIN = 24                                   # extra status polls before the drain loop goes back to the wait
FAST_NOTE = None                            # sc8850_notefast.fast_addr() を mods が入れる (開発版のみ)
EXT_SPIN = None                             # 2026-12-19 (Build 0177、開発版): (状態の番地, 長い待ちの回数)。表示の SysEx を組み立て中 (状態 = 2) は、
                                            # 待ちが尽きても 1 回だけ長く待つ (パケットの間で眠って起き直すと高い)。+12 は使ったかの印 (パケットの頭で 0)

HANDLER_LITERAL, STOCK_HANDLER = 0x275eec, 0x275f98
LOOP_LITERAL, STOCK_READ = 0x27647c, 0x275ecc
LOOP_ENTRY, LOOP_CONT = 0x27641c, 0x276460
TASK_WAIT, TASK_RETRY = 0x27623e, 0x276440
MBI_DATA, MBI_STATUS = 0x580000, 0x580001
STATE = 0x105cbd0
USB0_TCB, SET_FLAG_IRQ = 0xfffff088, 0x29ec
FORWARD_LITERAL, SET_FLAG = 0x25aa00, 0x2942     # 0x25a954's r14 (its only use: the consumer flag at 0x25aa1c)
COPY8_AT, COPY8_END = 0x2040dc, 0x2040fe            # 0x2040a0's bytewise copy (r2 = event, r3 = ring slot)
ORIG = {FORWARD_LITERAL: SET_FLAG.to_bytes(4, 'big'),
        COPY8_AT: bytes.fromhex('6020331c2300' + ''.join(f'842{k}803{k}' for k in range(1, 8))),
        LOOP_ENTRY: bytes.fromhex('d2166320'), LOOP_CONT: bytes.fromhex('d3056230'),
        HANDLER_LITERAL: STOCK_HANDLER.to_bytes(4, 'big'), LOOP_LITERAL: STOCK_READ.to_bytes(4, 'big')}


class A(Asm):
    def bra(self, label):
        self.fix.append((len(self.w), 'bra', label))
        self.w.append(0)

    def finish(self):
        fix, self.fix = self.fix, []
        for at, op, lab in fix:
            if op == 'bra':
                d = self.labels[lab] - (at + 2)
                assert -2048 <= d < 2048
                self.w[at] = 0xa000 | (d & 0xfff)
            else:
                self.fix.append((at, op, lab))
        return super().finish()


def irq_stub(loop_end):
    a = A(IRQ_STUB)
    a.w += [0x2f06, 0x2f16]                 # push r0, r1
    a.lit(1, MBI_STATUS)
    a.w += [0x6010, 0xc801]                 # mov.b @r1,r0 ; tst #1,r0
    a.br(0x89, 'out')                       # bt out: nothing there (stock: no action)
    a.w += [0xc9f0, 0x8850]                 # and #0xf0,r0 ; cmp/eq #0x50,r0
    a.br(0x8b, 'stock')                     # bf stock: events go to the stock handler
    a.lit(1, USB0_TCB)
    a.w += [0x6011, 0x4019, 0xc820]         # mov.w @r1,r0 (pending flags) ; shlr8 r0 ; tst #0x20,r0
    a.br(0x8b, 'out')                       # bf out: 0x2000 already pending
    a.w += [0x50f2]                         # mov.l @(8,r15),r0: the interrupted PC
    a.lit(1, LOOP_STUB)
    a.w += [0x3012]                         # cmp/hs r1,r0
    a.br(0x8b, 'flag')                      # bf flag: below the drain loop
    a.lit(1, loop_end)
    a.w += [0x3012]                         # cmp/hs r1,r0
    a.br(0x8b, 'out')                       # bf out: interrupted the drain loop, which polls before it waits
                                            # (its exit tail, from loop_end on, is outside: there the flag is needed)
    a.label('flag')
    a.lit(1, USB0_TCB)
    a.w += [0x2f46, 0x2f56, 0x4f22]         # push r4, r5, pr
    a.w += [0x6413]                         # mov r1,r4
    a.lit(5, 0x2000)
    a.lit(1, SET_FLAG_IRQ)
    a.w += [0x410b, 0x0009]                 # jsr @r1 ; nop
    a.w += [0x4f26, 0x65f6, 0x64f6]         # pop pr, r5, r4
    a.label('out')
    a.w += [0x61f6, 0x60f6, 0x002b, 0x0009]  # pop r1, r0 ; rte ; nop
    a.label('stock')
    a.w += [0x61f6]                         # pop r1
    a.lit(0, STOCK_HANDLER)
    a.w += [0x402b, 0x60f6]                 # jmp @r0 ; pop r0 (as the ROM's trampoline 0x2088)
    return a.finish()


def loop_stub(spin=SPIN):
    """USB0 task context: r8 = SCRX TCB 0xfffff154, r9 = 0x2942, r11 = 0x4000, r12 = 0x28c0, r13 = 0x25a846,
    r14 = 0x2ed0 (kept); packet buffer @(0x18,r15)."""
    assert 1 <= spin < 128
    a = A(LOOP_STUB)
    a.label('top')
    a.lit(5, MBI_DATA)
    a.lit(6, STATE)
    a.w += [0x67f3, 0x7718]                 # mov r15,r7 ; add #24,r7
    a.w += [0x0102, 0x6013, 0xcb70, 0x400e]  # stc sr,r1 ; mov r1,r0 ; or #0x70,r0 ; ldc r0,sr (mask while reading)
    a.w += [0xe300 | spin]                  # mov #spin,r3
    a.label('next')
    a.w += [0x8451, 0xc801]                 # mov.b @(1,r5),r0 ; tst #1,r0
    a.br(0x8b, 'have')                      # bf have
    a.w += [0x4310]                         # dt r3
    a.br(0x8b, 'next')                      # bf next (poll again)
    if EXT_SPIN:
        assert 1 <= EXT_SPIN[1] < 128
        a.lit(4, EXT_SPIN[0])
        a.w += [0x6042, 0x8802]             # mov.l @r4,r0 ; cmp/eq #2,r0 (表示の SysEx を組み立て中)
        a.br(0x8b, 'idle0')
        a.w += [0x5043, 0x2008]             # mov.l @(12,r4),r0 ; tst r0,r0 (まだ長く待っていない)
        a.br(0x8b, 'idle0')
        a.w += [0xe001, 0x1403]             # mov #1,r0 ; mov.l r0,@(12,r4)
        a.w += [0xe300 | EXT_SPIN[1]]       # mov #ext,r3
        a.bra('next')
        a.w += [0x0009]
        a.label('idle0')
    a.bra('idle')
    a.w += [0x0009]
    a.label('have')
    a.w += [0xc905, 0x8805]                 # and #5,r0 ; cmp/eq #5,r0
    a.br(0x89, 'first')
    a.w += [0x6062, 0x2008]                 # mov.l @r6,r0 ; tst r0,r0
    a.br(0x89, 'discard')                   # state 0: the byte is read and dropped (as 0x275f2a)
    a.w += [0x6250, 0x0724, 0x7001, 0x8804]  # mov.b @r5,r2 ; mov.b r2,@(r0,r7) ; add #1,r0 ; cmp/eq #4,r0
    a.br(0x89, 'complete')
    a.w += [0x2602]                         # mov.l r0,@r6
    a.bra('next')
    a.w += [0xe300 | spin]
    a.label('discard')
    a.w += [0x6250]                         # mov.b @r5,r2
    a.bra('next')
    a.w += [0xe300 | spin]
    a.label('first')
    a.w += [0x6250, 0x2720, 0xe001, 0x2602]  # mov.b @r5,r2 ; mov.b r2,@r7 ; mov #1,r0 ; mov.l r0,@r6
    if EXT_SPIN:
        a.lit(4, EXT_SPIN[0] + 12)
        a.w += [0xe000, 0x2402]             # mov #0,r0 ; mov.l r0,@r4 (長い待ちの印を戻す)
    a.bra('next')
    a.w += [0xe300 | spin]
    a.label('complete')
    a.w += [0xe000, 0x2602, 0x410e]         # mov #0,r0 ; mov.l r0,@r6 ; ldc r1,sr (unmask)
    if FAST_NOTE:                           # 2026-10-21 (Build 0100、tools/custom/sc8850_notefast.py): ノート・オン / オフは SCRX を通さずにリングへ
        a.w += [0x54f6]                     # mov.l @(0x18,r15),r4
        a.lit(0, FAST_NOTE)
        a.w += [0x400b, 0x0009]             # jsr @r0 ; nop  (T = 1: リングへ入れた)
        a.br(0x89, 'top')                   # bt top
    a.w += [0x54f6, 0x4d0b, 0xe505]         # mov.l @(0x18,r15),r4 ; jsr @r13 (0x25a846) ; mov #5,r5
    a.w += [0x8801]                         # cmp/eq #1,r0
    a.br(0x89, 'full')
    a.w += [0x6081, 0x20b8]                 # mov.w @r8,r0 ; tst r11,r0
    a.br(0x8b, 'top')                       # bf top: SCRX's 0x4000 already pending
    a.w += [0x65b3, 0x490b, 0x6483]         # mov r11,r5 ; jsr @r9 (0x2942) ; mov r8,r4
    a.bra('top')
    a.w += [0x0009]
    a.label('full')
    a.lit(0, TASK_RETRY)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop (stock: wait for room, send, flag, then 0x276460)
    a.label('idle')                         # last: an interrupt from here on (after the unmask) must set the flag
    a.lit(2, USB0_TCB)
    a.lit(4, 0xffffdfff)
    a.w += [0x6021, 0x2049, 0x2201]         # mov.w @r2,r0 ; and r4,r0 ; mov.w r0,@r2 (pending 0x2000 off)
    a.w += [0x410e]                         # ldc r1,sr
    a.lit(0, TASK_WAIT)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    return a.finish(), LOOP_STUB + 2 * a.labels['idle']


def flag_stub():
    """In place of 0x2942(r4 = TCB, r5 = bits) for a task: nothing when all the bits are pending already (the RTOS
    call would leave the flags as they are and the task's state unchanged)."""
    a = A(FLAG_STUB)
    a.w += [0x6041, 0x2059, 0x3050]         # mov.w @r4,r0 ; and r5,r0 ; cmp/eq r5,r0
    a.br(0x8b, 'go')
    a.w += [0x000b, 0x0009]                 # rts ; nop
    a.label('go')
    a.lit(0, SET_FLAG)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    return a.finish()


def copy8_stub():
    a = A(COPY8_STUB)
    a.w += [0x6023, 0xc803]                 # mov r2,r0 ; tst #3,r0
    a.br(0x8b, 'bytes')
    a.w += [0x6022, 0x2302, 0x5021, 0x000b, 0x1301]   # mov.l @r2,r0 ; mov.l r0,@r3 ; mov.l @(4,r2),r0 ; rts ; mov.l r0,@(4,r3)
    a.label('bytes')
    a.w += [0x6020, 0x2300] + [w for k in range(1, 8) for w in (0x8420 | k, 0x8030 | k)]   # as the stock code
    a.w += [0x000b, 0x0009]
    return a.finish()


def copy8_call():
    """0x2040dc-0x2040fe: slot address as stock (add r1,r3), call the stub (PR is saved by 0x2040a0 itself), then on at 0x2040fe."""
    w = [0x331c, 0xd102, 0x410b, 0x0009, 0xa000 | ((COPY8_END - (COPY8_AT + 8) - 4) // 2), 0x0009]   # add r1,r3 first
    assert COPY8_AT + 12 == 0x2040e8 and (0x2040e8 - (((COPY8_AT + 2) & ~3) + 4)) // 4 == 2
    w += [COPY8_STUB >> 16, COPY8_STUB & 0xffff]
    w += [0x0009] * ((COPY8_END - COPY8_AT) // 2 - len(w))
    return b''.join(x.to_bytes(2, 'big') for x in w)


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    for at, data in ORIG.items():
        assert img[at - BASE:at - BASE + len(data)] == data, hex(at)
    loop, loop_end = loop_stub()
    irq = irq_stub(loop_end)
    assert IRQ_STUB + len(irq) <= LOOP_STUB and LOOP_STUB + len(loop) <= END
    jump = lambda at: bytes.fromhex(f'd3{(LOOP_LITERAL - ((at & ~3) + 4)) // 4:02x}432b0009')
    out = [(IRQ_STUB - BASE, irq), (LOOP_STUB - BASE, loop),
           (HANDLER_LITERAL - BASE, IRQ_STUB.to_bytes(4, 'big')), (LOOP_LITERAL - BASE, LOOP_STUB.to_bytes(4, 'big')),
           (LOOP_ENTRY - BASE, jump(LOOP_ENTRY)), (LOOP_CONT - BASE, jump(LOOP_CONT)),
           (FLAG_STUB - BASE, flag_stub()), (FORWARD_LITERAL - BASE, FLAG_STUB.to_bytes(4, 'big')),
           (COPY8_STUB - BASE, copy8_stub()), (COPY8_AT - BASE, copy8_call())]
    assert FLAG_STUB + len(out[6][1]) <= COPY8_STUB and COPY8_STUB + len(out[8][1]) <= STUBS_END
    for off, data in out[:2] + [out[6], out[8]]:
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
