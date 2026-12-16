#!/usr/bin/env python3
"""Firmware patch for bug candidate #14 (the effects' idle DC): a routine in free program flash that
the 50 Hz effect task calls instead of the chorus tick 0x25c240. It calls that tick, then, once per
idle period (free voices at RAM 0x10004ac == 128), drains the three effect-input DC blockers of the
XP effect DSPs (chip 0 slots 97 / 147 with inputs 95 / 145, chip 1 slot 95 with input 93): leak
coefficient -1.0 (0x2000) and input coefficient 0 for ~0.2 ms, then back to 0x3fe0 / 0x1ff0, using
the firmware's own CRAM writer 0x27252a (r4 slot, r5 value, r6 chip base). On the first idle tick
and every 64 ticks (~1.3 s) after, so that a reverb input still fed by a ringing chorus / delay is
drained again once that tail is gone. Tick counter: RAM byte 0x107fff0 (unused after boot), 0 while
voices sound.

    local/venv/bin/python tools/custom/sc8850_dcfix_patch.py patches      # print (address, bytes)
    local/venv/bin/python tools/custom/sc8850_dcfix_patch.py image OUT.bin [--version 113C --build 1 --when 2026-10-03T12:00:00]

The image is also marked as a custom build: the VERSION screen shows Version 113C (the version word
0x0113 the USB sub-MCU gets at boot is unchanged), Build 0001 and the build date / time, and the
updater's "Update complete!" shows the same date / time.
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401

ORG = 0x2a1000                 # free flash (0x2a0ed0-0x2e0000 is erased)
HOOK_LITERAL = 0x26feb0        # the 50 Hz task's literal for 'JSR 0x25c240' (used only there)
ORIG = 0x25c240
FREE_VOICES = 0x10004ac
FLAG = 0x107fff0
CRAM_WRITE = 0x27252a
CHIP0, CHIP1 = 0xa00000, 0xa80000
BLOCKERS = ((CHIP0, 95, 97), (CHIP0, 145, 147), (CHIP1, 93, 95))   # (chip, input slot, leak slot)
LEAK, INPUT = 0x3fe0, 0x1ff0
DRAIN_LOOPS = 2000             # ~0.2 ms at 28 MHz (dt / bf = 2 instructions a turn)
# The insertion EFX (LSP, MB87837) can hold a DC or a small limit cycle of its own in its data ring
# and its delay memory (e.g. GTR Multi 3: -712 LSB in the emulator, -1122 / -1266 on the hardware;
# flangers, pitch shifters, modulated delays). Only clearing both ends it. After RELOAD_TICKS idle
# ticks (~4.7 s, so a delay tail has died away), if the EFX setup sequence is at rest (state RAM
# 0x1053c48 == 0), it is restarted at state 1 with the same type: the firmware's own type-change
# steps (0x226e20 table, stepped by 0x270144 right after this hook) load the ERAM-clearing program 1,
# then the program and parameters again. While program 1 runs (state 4, ~4 ticks; it uses no ring) the
# ring (LSP host 0x00-0x7f) is zeroed on every idle tick with the host write sequence of 0x2711f8
# (wait for 0x5c0003 bit 0 clear, interrupts masked, data 0x5c0004-2, address 0x5c0001-0), so the
# reloaded program starts from an empty ring and ERAM (clearing one after the other is not enough:
# the stale ring refills the delay memory), and once more when the sequence is back at rest
# (POST_TICKS: the reload's own start-up transient leaves no state behind). Once per idle period
# (a reload kicks the effect a little: repeating it would leave a new small DC each time); the XP
# drain follows within 64 ticks. Counter: RAM byte FLAG + 1, stops at 255.
LSP = 0x5c0000
EFX_STATE = 0x1053c48
ERAM_CLEAR_STATE = 4
RELOAD_TICKS = 236             # compared as sign-extended bytes (-20, -2)
POST_TICKS = 254


class Asm:
    """Just the SH-2 instructions this routine needs; PC-relative literals are placed in a pool."""
    def __init__(self, org):
        self.org, self.code, self.fix, self.labels, self.lits = org, [], [], {}, []

    def pc(self):
        return self.org + 2 * len(self.code)

    def w(self, v):
        self.code.append(v & 0xffff)

    def label(self, n):
        self.labels[n] = self.pc()

    def movl(self, value, rn):          # mov.l @(disp,PC),Rn
        self.fix.append(('l', len(self.code), value))
        self.w(0xd000 | rn << 8)

    def movw(self, value, rn):          # mov.w @(disp,PC),Rn (sign-extended)
        self.fix.append(('w', len(self.code), value))
        self.w(0x9000 | rn << 8)

    def br(self, op, target):           # bf / bt / bra to a label
        self.fix.append((op, len(self.code), target))
        self.w({'bf': 0x8b00, 'bt': 0x8900, 'bra': 0xa000}[op])

    def finish(self):
        # literal pool after the code, longs aligned
        pool, wpool = {}, {}
        for kind, _, v in self.fix:
            if kind == 'l':
                pool.setdefault(v, None)
            elif kind == 'w':
                wpool.setdefault(v, None)
        if len(self.code) % 2:
            self.w(0x0009)
        base = self.pc()
        for i, v in enumerate(pool):
            pool[v] = base + 4 * i
        wbase = base + 4 * len(pool)
        for i, v in enumerate(wpool):
            wpool[v] = wbase + 2 * i
        for kind, idx, v in self.fix:
            ipc = self.org + 2 * idx
            if kind == 'l':
                disp = (pool[v] - ((ipc + 4) & ~3)) // 4
                assert 0 <= disp < 256
                self.code[idx] |= disp
            elif kind == 'w':
                disp = (wpool[v] - (ipc + 4)) // 2
                assert 0 <= disp < 256
                self.code[idx] |= disp
            else:
                disp = (self.labels[v] - (ipc + 4)) // 2
                if kind == 'bra':
                    assert -2048 <= disp < 2048
                    self.code[idx] |= disp & 0xfff
                else:
                    assert -128 <= disp < 128
                    self.code[idx] |= disp & 0xff
        out = b''.join(struct.pack('>H', x) for x in self.code)
        out += b''.join(struct.pack('>I', v) for v in pool)
        out += b''.join(struct.pack('>H', v & 0xffff) for v in wpool)
        return out


def routine(xp_drain=True):
    a = Asm(ORG)
    a.w(0x4f22)                         # sts.l pr,@-r15
    a.w(0x2fe6)                         # mov.l r14,@-r15
    a.w(0x2fd6)                         # mov.l r13,@-r15
    a.movl(ORIG, 0)
    a.w(0x400b)                         # jsr @r0
    a.w(0x0009)                         # nop
    a.movl(FREE_VOICES, 1)
    a.w(0x6011)                         # mov.w @r1,r0
    a.movw(128, 2)
    a.w(0x3020)                         # cmp/eq r2,r0
    a.movl(FLAG, 14)
    a.br('bf', 'busy')
    a.w(0x84e1)                         # mov.b @(1,r14),r0 (idle ticks for the EFX reset, stops at 255 = -1)
    a.w(0x88ff)                         # cmp/eq #-1,r0
    a.br('bt', 'counted')
    a.w(0x7001)                         # add #1,r0
    a.w(0x80e1)                         # mov.b r0,@(1,r14)
    a.w(0x84e1)                         # mov.b @(1,r14),r0 (sign-extended)
    a.label('counted')
    a.movl(EFX_STATE, 5)
    a.w(0x8800 | (RELOAD_TICKS - 256) & 0xff)   # cmp/eq #-20,r0
    a.br('bf', 'noreload')
    a.w(0x6352)                         # mov.l @r5,r3 (EFX setup sequence state)
    a.w(0x2338)                         # tst r3,r3
    a.br('bf', 'xp')                    # busy (a type change, or EFX off): not now
    a.w(0xe301)                         # mov #1,r3
    a.w(0x2532)                         # mov.l r3,@r5 (restart: ERAM clear, program and parameters again)
    a.br('bra', 'xp')
    a.w(0x0009)
    a.label('noreload')
    a.w(0x6303)                         # mov r0,r3 (ticks)
    a.w(0x6052)                         # mov.l @r5,r0
    a.w(0x8800 | ERAM_CLEAR_STATE)      # cmp/eq #4,r0 (program 1 is clearing the ERAM)
    a.br('bt', 'ring')
    a.w(0x2008)                         # tst r0,r0 (the sequence at rest?)
    a.br('bf', 'xp')
    a.w(0x6033)                         # mov r3,r0
    a.w(0x8800 | (POST_TICKS - 256) & 0xff)   # cmp/eq #-2,r0
    a.br('bf', 'xp')
    a.label('ring')
    a.movl(LSP, 4)
    a.w(0xe100)                         # mov #0,r1 (ring address)
    a.label('lsp')
    a.w(0x8443)                         # mov.b @(3,r4),r0 (host interface busy)
    a.w(0xc801)                         # tst #1,r0
    a.br('bf', 'lsp')
    a.w(0x0302)                         # stc sr,r3
    a.w(0x6033)                         # mov r3,r0
    a.w(0xcbf0)                         # or #0xf0,r0 (mask interrupts)
    a.w(0x400e)                         # ldc r0,sr
    a.w(0xe000)                         # mov #0,r0
    a.w(0x8044)                         # mov.b r0,@(4,r4) data bits 23-16
    a.w(0x8043)                         # mov.b r0,@(3,r4) data bits 15-8
    a.w(0x8042)                         # mov.b r0,@(2,r4) data bits 7-0
    a.w(0x8041)                         # mov.b r0,@(1,r4) address bit 8
    a.w(0x2410)                         # mov.b r1,@r4 address bits 7-0 (starts the write)
    a.w(0x430e)                         # ldc r3,sr
    a.w(0x7101)                         # add #1,r1
    a.w(0x6013)                         # mov r1,r0
    a.w(0xc880)                         # tst #0x80,r0
    a.br('bt', 'lsp')
    a.label('xp')
    if not xp_drain:                    # the XP blockers are fixed in their DSP program (xp_microcode)
        a.br('bra', 'done')
        a.w(0x0009)
    a.w(0x60e0)                         # mov.b @r14,r0 (ticks since the last drain in this idle period)
    a.w(0x7001)                         # add #1,r0
    a.w(0xc93f)                         # and #63,r0
    a.w(0x2e00)                         # mov.b r0,@r14
    a.w(0x8801)                         # cmp/eq #1,r0 (drain on the first idle tick and every 64 ticks after)
    a.br('bf', 'done')
    a.movl(CRAM_WRITE, 13)

    def write(chip, slot, value):
        a.movw(slot, 4)
        if value == 0:
            a.w(0xe500)                 # mov #0,r5
        else:
            a.movw(value, 5)
        a.movl(chip, 6)
        a.w(0x4d0b)                     # jsr @r13
        a.w(0x0009)
    for chip, inp, leak in BLOCKERS:
        write(chip, leak, 0x2000)
        write(chip, inp, 0)
    a.movw(DRAIN_LOOPS, 1)
    a.label('wait')
    a.w(0x4110)                         # dt r1
    a.br('bf', 'wait')
    for chip, inp, leak in BLOCKERS:
        write(chip, inp, INPUT)
        write(chip, leak, LEAK)
    a.br('bra', 'done')
    a.w(0x0009)
    a.label('busy')
    a.w(0xe000)                         # mov #0,r0
    a.w(0x2e00)                         # mov.b r0,@r14
    a.w(0x80e1)                         # mov.b r0,@(1,r14)
    a.label('done')
    a.w(0x6df6)                         # mov.l @r15+,r13
    a.w(0x6ef6)                         # mov.l @r15+,r14
    a.w(0x4f26)                         # lds.l @r15+,pr
    a.w(0x000b)                         # rts
    a.w(0x0009)
    return a.finish()


# --- custom build marking -------------------------------------------------------------------
# The VERSION screen (test mode / [F3][PART<][DEC]) shows Version and Build as 4 digits from the
# formatter 0x29ae00 (each nibble + '0', so no letters; the build number is shown as hex digits, so the screen gets it as 16-bit BCD from an accessor of ours: 0000-9999) and the build date / time strings of the table
# at 0x220d50. The version word 0x0113 itself also goes to the USB sub-MCU at boot (handshake 0x27607a,
# answers its 0xFB / 0xFC requests), so it stays; only the screen's call is pointed at a new accessor.
FORMATTER = 0x29ae00           # replaced by a jump to FMT_ORG (callers: 6 BSRs in the VERSION screen)
FMT_ORG = 0x2a1200
VER_ORG = 0x2a1240
VERSION_SCREEN_LITERAL = 0x29ae78   # the VERSION screen's literal for 'JSR 0x220d3a' (version accessor)
BUILD_SCREEN_LITERAL = 0x29ae7c     # its literal for 'JSR 0x220d40' (build accessor; the screen is its only caller)
BLD_ORG = 0x2a1260
BUILD_INSN = 0x220d42          # 'MOV #41,R0' in the delay slot of the build accessor (Build 0029)
DATE_STR, TIME_STR = 0x22077c, 0x220787          # "11/28/2000", "14:31:49"
TAIL_DATE = 0x2fffee           # "11/28/00" + "14:57:18": the updater's "Update complete! Date / Time"


def formatter():
    """4 hex digits of r5 into r4[0..3], most significant first; A-F as letters."""
    a = Asm(FMT_ORG)
    a.w(0xe704)                         # mov #4,r7
    a.w(0x7403)                         # add #3,r4
    a.label('loop')
    a.w(0xe20f)                         # mov #15,r2
    a.w(0x2259)                         # and r5,r2
    a.w(0xe309)                         # mov #9,r3
    a.w(0x3237)                         # cmp/gt r3,r2
    a.br('bf', 'digit')
    a.w(0x7207)                         # add #7,r2 ('A' - '9' - 1)
    a.label('digit')
    a.w(0x7230)                         # add #48,r2
    a.w(0x2420)                         # mov.b r2,@r4
    a.w(0x74ff)                         # add #-1,r4
    for _ in range(4):
        a.w(0x4521)                     # shar r5
    a.w(0x4710)                         # dt r7
    a.br('bf', 'loop')
    a.w(0x000b)                         # rts
    a.w(0x0009)
    return a.finish()


def version_accessor(value):
    a = Asm(VER_ORG)
    a.movw(value, 0)
    a.w(0x000b)                         # rts
    a.w(0x0009)
    return a.finish()


def marking(version=0x113C, build=1, when=None):
    import datetime
    when = when or datetime.datetime.now()
    assert 0 <= build <= 9999
    bcd = int(str(build), 16)               # the screen prints the 16-bit value as hex digits, so BCD shows the decimal number (0026)
    jump = struct.pack('>HHHH', 0xd001, 0x402b, 0x0009, 0x0009) + struct.pack('>I', FMT_ORG)   # mov.l @(4,pc),r0; jmp @r0; nop; nop; .long
    return [(FMT_ORG, formatter()), (VER_ORG, version_accessor(version)),
            (FORMATTER, jump), (VERSION_SCREEN_LITERAL, struct.pack('>I', VER_ORG)),
            (BLD_ORG, version_accessor(bcd)), (BUILD_SCREEN_LITERAL, struct.pack('>I', BLD_ORG)),
            (DATE_STR, when.strftime('%m/%d/%Y').encode()), (TIME_STR, when.strftime('%H:%M:%S').encode()),
            (TAIL_DATE, when.strftime('%m/%d/%y%H:%M:%S').encode())]


# --- the XP effect-input DC blockers fixed at the source ----------------------------------------
# Each blocker keeps a state S (A = S + 0.998 x is its output, S += trunc(-A / 256)). The XP multiplier
# truncates toward zero, so with no input S stops anywhere in -255..255 and A stays there: the idle DC.
# A few instructions in program slots the firmware never rewrites move S one step toward zero every
# sample, S = max(S, min(S + 2, 1)) - 1 (S - 1 above zero, S + 1 below, 0 stays 0): S now always
# reaches exactly 0, and for any S beyond the dead band it is one more LSB of leak a sample. No
# multiply is issued (the multiplier and feedback latches the following slots read stay as they were).
# The DSP programs are loaded at every reset from the boot tables below (PRAM u32 x 288, then CRAM
# u16 x 288); slots, cells and the accumulator state at those places were checked against all
# reverb / chorus / delay macros (tools: dumpxpdsp, XPTRACE_WRITEPC on 0xa00000-0xb00000).
XP_TABLES = {0: (0x226280, 0x226700), 1: (0x225bc0, 0x226040)}
XP_NUDGES = (   # (chip, first slot, state cell, accumulator save cell or None, output cell, output capture slot, param load moved to)
    # Round 79: the nudges drive the blocker's OUTPUT A = S + 0.998 x to 0 (S -= clamp(A, -1, 1)), not the state S:
    # the EFX (LSP) keeps a constant DC on its send words (i3[19], e.g. -256), and a state nudge then settles where it
    # balances the leak and lets up to ~255 LSB through into the delay / chorus loops (the reverb's #37 again). A is
    # in the accumulator right after the blocker's 'acc = S + 0.998 x' slot and is kept in a free IRAM3 cell there.
    (0, 131, 0x08, None, 0x1c, 147, None),   # Chorus input blocker (slots 145-149); slots 131-138 are empty, the accumulator dead
    (0, 247, 0x11, 0x01, 0x1d, 97, 96),      # Delay input blocker (95-99); after the program's last slot 246, within 256.
    # Slot 97's store field held the load of the parameter cell i3[3a] (it only sets the parameter latch, first read by
    # slot 102): that load moves to slot 96 (store field free, no parameter-latch reader in 96-97) and 97 keeps A.
    # chip 1's reverb input blocker: xp1_input_nudge (rounds 78-79)
)

# --- XP1 output junction: one DC blocker on the effects sum, per channel ---------------------------
# XP1 (the DAC chip) forms each output channel as: EFX return (XP0 SDIA word 2 / 4, slot 190 / 210) and
# its own dry mix, through two first-order sections (191-199 / 211-219), + chorus / delay (SDIA word 3 /
# 5) + a second dry mix + the reverb output (IRAM3 09 / 0a, slot 202 / 222), then x master (204 / 224).
# Every effect's idle DC (EFX of all 65 types, reverb, chorus, delay) is in that sum A. The junction keeps
# a state S per channel added to the reverb output cell (a unity path into A; the cells are read nowhere
# else) and updates it from A: S += trunc(-A / 8192) - clamp(A, -1, 1): a ~0.6 Hz high pass without dead
# band, A reaches exactly 0 with no input. A is stored at 204 / 224 (slots with a free memory field),
# S is added to the reverb cell next sample (184-187 / 207-210; 210's load moves to 209 so 210 can store),
# the updates run where the accumulator is dead (236-241 / 244-250). Cells 0b-0e are unused by chip 1.
J_SL, J_SR, J_AL, J_AR = 0x0b, 0x0c, 0x0d, 0x0e
J_LEAK = 0x3fff                # -1/8192: ~0.6 Hz


# --- #37 (rounds 78-79): chip 1's reverb input blocker gets a nudge too, on its OUTPUT --------------------------
# The junction below removes the reverb input blocker's stuck DC at the output, but the DC still runs through the
# reverb's feedback loops, whose truncating multiplies turn it into a self-sustained +-1..4 LSB pattern (#37, the
# hardware's residual: the blocker state i3[05] sits at 37 after a Hall 2 tail, and writing 0 there ends the residual
# for good). Nudging the state S toward 0 (as the chorus / delay blockers do, Build 0035) is not enough when a constant
# DC keeps coming in (an EFX's send to the reverb, e.g. 3 Tap Delay): S then settles where the nudge and the leak
# balance and about 200 LSB pass. So the nudge works on the blocker's output A = S + 0.998 x instead:
# S -= clamp(A, -1, 1) every sample, which ends with A exactly 0 for any constant input (A = S with no input, as before).
# A is in the accumulator at slot 98 (whose store field is free): it is kept in IRAM3 cell A_CELL there.
# The six slots: chip 1 has no six in a row with a dead accumulator, so slots 0-3 (they copy proc[3e] / proc[3f] to
# mix[08] / mix[09]) move to 1-4 (4 is empty), slot 0 keeps its io event and takes the store, and 251-255 (empty,
# after the program's last slot 250, within the 256 executed) do the rest: the accumulator is dead from 250 to slot 1,
# and none of these slots issues a multiply.
XP1_NUDGE_CELL, XP1_A_CELL, XP1_A_SLOT = 0x05, 0x1e, 98


def xp1_input_nudge(P, C):
    """P, C: chip 1 boot PRAM / CRAM lists (modified in place)."""
    assert P[4] & 0x0fffffff == 0 and C[4] == 0
    for sl in range(251, 256):
        assert P[sl] & 0x0fffffff == 0 and C[sl] == 0, sl
    assert (P[XP1_A_SLOT] >> 14) & 3 == 0, 'slot 98 store field in use'
    io0 = P[0] & 0x0e000000
    assert all(P[sl] & 0x0fff0000 == 0 for sl in range(1, 4)) and P[0] & 0x01ff0000 == 0   # no io / ERAM bits to carry
    for sl in (4, 3, 2, 1):
        P[sl], C[sl] = (P[sl - 1] & 0x0000ffff) | (P[sl] & 0xf0000000), C[sl - 1]
    P[XP1_A_SLOT] |= (3 << 14) | ((0xc0 | XP1_A_CELL) << 6)            # A_CELL <- A (the accumulator there)
    body = [xp_slot(1, XP1_A_CELL),                                     # load A
            xp_slot(op=0x30, cram=0x0004),                              # acc = A        (parallel: no multiply)
            (xp_slot(1, XP1_NUDGE_CELL)[0] | 0x0e, 1),                  # acc = min(acc, 1); load S
            xp_slot(op=0x1e, cram=0x7fff),                              # acc = max(acc, -1)
            xp_slot(op=0x30, cram=0x0007)]                              # acc = S - clamp(A)
    for k, (w, c) in enumerate(body):
        P[251 + k], C[251 + k] = (P[251 + k] & 0xf0000000) | w, c
    w, c = xp_slot(3, XP1_NUDGE_CELL)                                   # S <- acc (next sample's slot 0)
    P[0], C[0] = (P[0] & 0xf0000000) | io0 | w, c


def xp1_junction(P, C):
    """P, C: chip 1 boot PRAM / CRAM lists (modified in place)."""
    def put(slot, store=None, cell=None, op=None, cram=None, mem=None):
        w = P[slot]
        if store is not None:
            m = (0xc0 | cell) if cell is not None else mem
            w = (w & ~(0xff << 6) & ~(3 << 14)) | (store << 14) | (m << 6)
        if op is not None:
            w = (w & ~0x3f) | op
        P[slot] = w
        if cram is not None:
            C[slot] = cram & 0xffff
    for sl in range(185, 190):
        assert P[sl] & 0x0fffffff == 0
    P[184] &= 0x0e000000                      # keep the io event
    for sl in (207, 208, 209, 236, 237, 238, 239, 246, 247, 248, 249, 250):
        assert P[sl] & 0x0fffffff == 0 and C[sl] == 0, sl
    # left: inject at 184-187, A at 204, update 244 / 246-250
    put(184, 1, 0x09)                         # load i3[09] (reverb L)
    put(185, 1, J_SL, op=0x30, cram=0x0004)   # load S_L; acc = iram
    put(186, op=0x30, cram=0x0002)            # acc += iram (S_L)
    put(187, 3, 0x09)                         # i3[09] <- acc
    put(204, 3, J_AL)                         # A_L <- acc (the sum before master)
    put(244, 1, J_AL)                         # load A_L (latched through 245)
    put(246, 1, J_SL, op=0x24, cram=J_LEAK)   # load S_L; acc = A_L; mul <- A_L * -1/8192
    put(247, op=0x0e, cram=1)                 # acc = min(acc, 1)
    put(248, op=0x1e, cram=0x7fff)            # acc = max(acc, -1)
    put(249, op=0x30, cram=0x000c)            # acc = S + trunc(-A/1024) - clamp(A)
    put(250, 3, J_SL)                         # S_L <- acc
    # right: inject at 207-210, A at 224, update 234 / 236-241
    mem210 = (P[210] >> 6) & 0xff             # proc[34], read by 211's multiply
    put(207, 1, 0x0a)                         # load i3[0a] (reverb R)
    put(208, 1, J_SR, op=0x30, cram=0x0004)   # load S_R; acc = iram
    put(209, 1, mem=mem210, op=0x30, cram=0x0002)   # load proc[34] (moved from 210); acc += iram (S_R)
    put(210, 3, 0x0a)                         # i3[0a] <- acc (210 keeps its own op)
    put(224, 3, J_AR)
    put(234, 1, J_AR)
    put(236, 1, J_SR, op=0x24, cram=J_LEAK)
    put(237, op=0x0e, cram=1)
    put(238, op=0x1e, cram=0x7fff)
    put(239, op=0x30, cram=0x000c)
    put(241, 3, J_SR)                         # S_R <- acc (241 keeps its op and io event)


def xp_slot(store=0, cell=0, op=0, cram=0):
    """(PRAM word without io / ERAM bits, CRAM) of one XP DSP slot; cell = IRAM3 index."""
    return (store << 14) | ((0xc0 | cell) << 6 if store else 0) | op, cram & 0xffff


def xp_nudge(cell, save=None, a_cell=None):
    load, put = (lambda c: xp_slot(1, c)), (lambda c: xp_slot(3, c))
    if a_cell is None:                         # S = max(S, min(S + 2, 1)) - 1 (the state toward 0)
        body = [load(cell),
                xp_slot(op=0x1f, cram=2),          # acc = iram + 2
                xp_slot(op=0x0e, cram=1),          # acc = min(acc, 1)
                xp_slot(op=0x30, cram=0x000b),     # acc = max(acc, iram)   (parallel op, no multiply)
                xp_slot(op=0x0f, cram=0x7fff),     # acc = acc - 1
                put(cell)]
    else:                                      # S -= clamp(A, -1, 1) (the output toward 0)
        body = [load(a_cell),
                xp_slot(op=0x30, cram=0x0004),                  # acc = A        (parallel: no multiply)
                (xp_slot(1, cell)[0] | 0x0e, 1),                # acc = min(acc, 1); load S
                xp_slot(op=0x1e, cram=0x7fff),                  # acc = max(acc, -1)
                xp_slot(op=0x30, cram=0x0007),                  # acc = S - clamp(A)
                put(cell)]
    if save is not None:                       # the next sample's slot 0 reads the accumulator
        body = [put(save)] + body + [load(save), xp_slot(op=0x30, cram=0x0004)]   # acc = iram
    return body


def xp_microcode(rom, junction=True):
    out = []
    if junction:
        pram, cram = XP_TABLES[1]
        po, co = pram - 0x200000, cram - 0x200000
        P = list(struct.unpack('>288I', rom[po:po + 1152]))
        C = list(struct.unpack('>288H', rom[co:co + 576]))
        P0, C0 = list(P), list(C)
        xp1_junction(P, C)
        xp1_input_nudge(P, C)
        for sl in range(288):
            if P[sl] != P0[sl]:
                out.append((pram + 4 * sl, struct.pack('>I', P[sl])))
            if C[sl] != C0[sl]:
                out.append((cram + 2 * sl, struct.pack('>H', C[sl])))
    for chip, first, cell, save, a_cell, cap, moved in XP_NUDGES:
        pram, cram = XP_TABLES[chip]
        rd = lambda sl: struct.unpack('>I', rom[pram - 0x200000 + 4 * sl:pram - 0x200000 + 4 * sl + 4])[0]
        if moved is not None:                  # the capture slot's own load moves one slot earlier
            w_cap, w_mov = rd(cap), rd(moved)
            assert (w_mov >> 14) & 3 == 0 and (w_cap >> 14) & 3 == 1, (chip, moved, cap)
            out.append((pram + 4 * moved, struct.pack('>I', w_mov | (w_cap & 0x3fc0) | (1 << 14))))
            w_cap &= ~0xffc0
        else:
            w_cap = rd(cap)
            assert (w_cap >> 14) & 3 == 0, (chip, cap)
        out.append((pram + 4 * cap, struct.pack('>I', w_cap | (3 << 14) | ((0xc0 | a_cell) << 6))))   # A_CELL <- A
        for k, (word, coef) in enumerate(xp_nudge(cell, save, a_cell)):
            slot = first + k
            assert slot < 256
            po, co = pram - 0x200000 + 4 * slot, cram - 0x200000 + 2 * slot
            old = struct.unpack('>I', rom[po:po + 4])[0]
            assert old & 0x0001ffff == 0 and struct.unpack('>H', rom[co:co + 2])[0] == 0, (chip, slot)
            out.append((pram + 4 * slot, struct.pack('>I', (old & 0x0fff0000) | word)))   # keep io / ERAM bits
            out.append((cram + 2 * slot, struct.pack('>H', coef)))
    return out


# --- the EFX (LSP) programs with their input DC blockers fixed (tools/custom/lsp_blockfix.py) ----------
# The loader 0x271088 takes program n from the index 0x22f448 (u16 word offset, u16 word count; words from
# 0x22f55c). Patched programs are longer, so the whole set is rebuilt in free flash and the loader's two
# literals (0x27114c index, 0x271150 base; no other code refers to them) point there.
LSP_INDEX, LSP_BASE, LSP_COUNT = 0x22f448, 0x22f55c, 69
NEW_INDEX, NEW_BASE = 0x2a1d00, 0x2a2000
LOADER_INDEX_LIT, LOADER_BASE_LIT = 0x27114c, 0x271150


def lsp_relocate(rom, fixed):
    """fixed: {program number: [24-bit words]} replacing the ROM's. Returns [(address, bytes)]."""
    index, blob = b'', b''
    for n in range(LSP_COUNT):
        o = LSP_INDEX - 0x200000 + 4 * n
        off, cnt = struct.unpack('>HH', rom[o:o + 4])
        words = fixed.get(n)
        data = b''.join(struct.pack('>I', w & 0xffffff) for w in words) if words is not None else \
            rom[LSP_BASE - 0x200000 + 4 * off:LSP_BASE - 0x200000 + 4 * (off + cnt)]
        index += struct.pack('>HH', len(blob) // 4, len(data) // 4)
        blob += data
    assert len(blob) // 4 < 0x10000 and NEW_BASE + len(blob) < 0x2e0000 and NEW_INDEX + len(index) <= NEW_BASE
    return [(NEW_INDEX, index), (NEW_BASE, blob),
            (LOADER_INDEX_LIT, struct.pack('>I', NEW_INDEX)), (LOADER_BASE_LIT, struct.pack('>I', NEW_BASE))]


LSP_VALIDATION = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'local', 'builds', 'lsp_validation.json')


# Round 82: only the programs whose fix makes a measurable difference to the idle silence once the XP inputs drive
# their blockers' outputs to 0 (Build 0036; tools/bughunt/sc8850_efx_silence.py, 4 stimuli x 65 types, then hardware takes
# with and without the fix, local/hwtest/build37/): Rotary (9) and Tremolo Chorus (13) end in digital silence only with it
# (hardware too), Chorus//Delay (39) 4/4 with it against 3/4 without on the hardware (emulator 4/4 against 2/4).
# Dist-Delay (32) showed no hardware difference (4/4 both) and OD / OD2 (42) was worse with it (2/4 against 4/4), so they
# stay stock with the other 35 fixable programs (Distortion 4 and Rotary Multi 62 were worse with the fix too).
# Each program serves one EFX type.
# Round 84: Tremolo (52) and Auto Pan (53) come back with the blocker fix repaired (both blockers had taken the same entry
# word, one jump replacing the other; now one merged block): digital silence after the chord in all 4 stimuli (emulator).
LSP_KEEP = (9, 13, 39, 52, 53)
# Round 85: hand-made fixes (tools/custom/lsp_blockfix.py HAND) for programs whose final blocker the tool cannot reach
LSP_HAND = (4, 20, 21, 25, 26, 27, 28, 29, 30, 31, 32, 36, 42, 43, 49, 55, 57, 60, 61, 62, 63)


def lsp_fixed_programs():
    """{program number: words} for the EFX programs (LSP_KEEP) whose input DC blockers tools/custom/lsp_blockfix.py fixes."""
    import json
    import lsp_blockfix as B
    valid = json.load(open(LSP_VALIDATION))
    out = {}
    for n, _, w in B.programs():
        if n not in LSP_KEEP:
            continue
        v = valid.get(str(n), {})
        if not v.get('keep_fix', False):
            continue                       # tools/dsp/lsp_validate.py: the fix would make the idle output move
        new, used, _ = B.patch3(w, B.protected(n), limit=v.get('limit'))
        if new is not None and used:
            out[n] = new
    for n, _, w in B.programs():
        if n in LSP_HAND:
            out[n] = B.HAND[n](w)
    return out


def patches(mark=None, xp_root=True, rom=None, routine_on=True, lsp=False):
    out = [(ORG, routine(xp_drain=not xp_root)), (HOOK_LITERAL, struct.pack('>I', ORG))] if routine_on else []
    if xp_root:
        out += xp_microcode(rom)
    if lsp:
        out += lsp_relocate(rom, lsp_fixed_programs())
    if mark is not None:
        out += mark
    return out


def image(src, dst, mark=None, xp_root=True, routine_on=True, lsp=False):
    d = bytearray(open(src, 'rb').read())
    for addr, b in patches(mark, xp_root, bytes(d), routine_on, lsp):
        o = addr - 0x200000
        if addr in (ORG, FMT_ORG, VER_ORG, NEW_INDEX, NEW_BASE):
            assert all(x == 0xff for x in d[o:o + len(b)])
        d[o:o + len(b)] = b
    # the updater's image checksum: 16-bit word sum of all words but the last == the last word
    s = sum(struct.unpack('>%dH' % (len(d) // 2 - 1), bytes(d[:-2]))) & 0xffff
    d[-2:] = struct.pack('>H', s)
    open(dst, 'wb').write(d)


def main():
    import argparse
    import datetime
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=('patches', 'image'))
    ap.add_argument('out', nargs='?')
    ap.add_argument('--version', default='113C', help='shown on the VERSION screen (4 hex digits)')
    ap.add_argument('--build', type=int, default=1)
    ap.add_argument('--when', help='build date and time, YYYY-MM-DDTHH:MM:SS (default now)')
    ap.add_argument('--no-mark', action='store_true')
    ap.add_argument('--xp-drain', action='store_true', help='Build 0002 style: drain the XP blockers when idle instead of fixing their DSP program')
    ap.add_argument('--no-routine', action='store_true', help='leave out the SH idle routine (LSP reload)')
    ap.add_argument('--lsp', action='store_true', help='EFX programs with their input DC blockers fixed (relocated set)')
    a = ap.parse_args()
    when = datetime.datetime.fromisoformat(a.when) if a.when else datetime.datetime.now().replace(microsecond=0)
    mark = None if a.no_mark else marking(int(a.version, 16), a.build, when)
    if a.cmd == 'patches':
        import paths
        for addr, b in patches(mark, not a.xp_drain, open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()):
            print(f'{addr:06x} {len(b):4d} B  {b.hex(" ")}')
    else:
        import paths
        image(os.path.join(paths.ROMS, 'sc8850_program.bin'), a.out, mark, not a.xp_drain, not a.no_routine, a.lsp)


if __name__ == '__main__':
    main()
