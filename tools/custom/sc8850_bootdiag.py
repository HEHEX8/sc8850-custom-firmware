#!/usr/bin/env python3
"""Boot-time diagnostics (measurement build, not for everyday use): time stamps of the start-up steps shown on the
play screen, so the hardware's 3.4 s to the play screen (emulator: 0.45 s) can be split up.

Clock: the firmware's millisecond counter *(0xfffff004) only runs once the RTOS has started MTU channel 0 (0x2208ee);
the C start-up before that (including the 32 KB program upload to the USB sub-MCU) runs with interrupts masked. MTU
channels 1 and 2 and the CMT are unused, so the reset stub makes channel 2 free-run at phi/1024 (28.224 MHz: 36.3 us a
tick) with channel 1 counting its overflows (cascade), a 32-bit clock from the program's reset entry; the program's
own TSTR write (OR.B #1) leaves them running.

Stamps (TCNT1:TCNT2, longs in DRAM 0x107f800, never used by the firmware and cleared at boot before the start-up calls):
  0-5  the C start-up 0x220db4 after each of its calls: 0x220e48, 0x21f100, internal ROM 0x3674, 0x2761a4 (the sub-MCU
       program upload with its handshake), 0x275be0, internal ROM 0x21ec (literals 0x220de4-0x220dfc)
  6    MAIN's initialisation 0x259e30 returned (literal 0x220e38)
  7    the first LCD flush (literal 0x2748c0, chained in front of whatever it points at)
After every full play-screen draw (literals 0x28cbc0 message 1 and 0x28cee8 message 3, chained behind whatever they
point at) two text lines are written with the small font 0x273c74, milliseconds since the reset entry, 4 digits each:
  dot row 11: upload start (after 0x3674), upload end (after 0x2761a4), start-up end (after 0x21ec), MAIN init done, first flush
  dot row 48, from column 11 (right of the instrument icon): after 0x220e48, after 0x21f100, after 0x275be0
Applied on the finished image (tools/custom/sc8850_build_custom.py --diag).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
RESET_VECTOR, RESET_ENTRY = 0x200000, 0x220c38
TSTR, TCR1, TCNT1, TCR2, TCNT2 = 0xffff8240, 0xffff8280, 0xffff8286, 0xffff82a0, 0xffff82a6
SLOTS = 0x107f800                   # 10 longs
GATHER = 0x107f830                  # the ten longs of the two lines, in display order
STARTUP_LITERALS = [0x220de4, 0x220de8, 0x220dec, 0x220df4, 0x220df8, 0x220dfc]
MAIN_INIT_LITERAL = 0x220e38
FLUSH_LITERAL = 0x2748c0
DRAW_LITERALS = [0x28cbc0, 0x28cee8]
DRAW_CHAR = 0x273c74
DIRTY = 0x105eeec
ROM_DIV, ROM_MOD = 0x4a4, 0x650
TICKS_PER_S = 28224000 // 1024      # 27562.5 -> ms = ticks * 1024 / 28224
ORG = 0x2b7a00
LINE1 = [2, 3, 5, 6, 7]             # slot indices: upload start, upload end, start-up end, MAIN init, first flush
LINE2 = [0, 1, 4]                   # after 0x220e48, 0x21f100, 0x275be0 (right of the instrument icon)
ROWS, COLS = (11, 48), (0, 11)


def stamp(a, slot):
    """r1-r3: TCNT1:TCNT2 -> long at slot."""
    a.lit(1, TCNT1)
    a.w += [0x6211, 0x4228]                 # mov.w @r1,r2 ; shll16 r2
    a.lit(1, TCNT2)
    a.w += [0x6311, 0x633d, 0x323b]         # mov.w @r1,r3 ; extu.w r3,r3 ; or r3,r2
    a.lit(1, slot)
    a.w += [0x2122]                         # mov.l r2,@r1


def reset_stub(org):
    a = Asm(org)
    a.lit(1, TCR2)
    a.w += [0xe007, 0x2100]                 # TCR2 = 7: phi/1024, free-running
    a.lit(1, TCR1)
    a.w += [0x2100]                         # TCR1 = 7: count TCNT2 overflows
    a.lit(1, TCNT1)
    a.w += [0xe000, 0x2101]                 # TCNT1 = 0
    a.lit(1, TCNT2)
    a.w += [0x2101]                         # TCNT2 = 0
    a.lit(1, TSTR)
    a.w += [0x6010, 0xcb06, 0x2100]         # TSTR |= 6
    a.lit(0, RESET_ENTRY)
    a.w += [0x402b, 0x0009]
    return a.finish()


def wrap_stub(org, target, slot):
    """Call target (arguments untouched), stamp afterwards, return target's R0."""
    a = Asm(org)
    a.w += [0x4f22]                         # sts.l pr,@-r15
    a.lit(1, target)
    a.w += [0x410b, 0x0009]                 # jsr @r1 ; nop
    stamp(a, slot)
    a.w += [0x4f26, 0x000b, 0x0009]         # lds.l @r15+,pr ; rts ; nop
    return a.finish()


def flush_stub(org, target, slot):
    """Stamp once (slot still 0), then the original flush."""
    a = Asm(org)
    a.lit(1, slot)
    a.w += [0x6212, 0x2228]                 # mov.l @r1,r2 ; tst r2,r2
    a.br(0x8b, 'go')
    stamp(a, slot)
    a.label('go')
    a.lit(1, target)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop
    return a.finish()


def draw_stub(org, target, draw):
    a = Asm(org)
    a.w += [0x4f22]
    a.lit(1, target)
    a.w += [0x410b, 0x0009]
    a.lit(1, draw)
    a.w += [0x410b, 0x0009]
    a.w += [0x4f26, 0x000b, 0x0009]
    return a.finish()


def draw_routine(org):
    a = Asm(org)
    a.w += [0x4f22, 0x2fe6, 0x2fd6, 0x2fc6, 0x2fb6, 0x2fa6, 0x2f96, 0x2f86]   # push pr, r14-r8
    a.lit(1, GATHER)
    a.lit(2, SLOTS)
    for k, idx in enumerate(LINE1 + LINE2):
        a.w += [0x5020 | idx, 0x1100 | k]   # mov.l @(4 idx,r2),r0 ; mov.l r0,@(4 k,r1)
    a.lit(9, GATHER)
    a.w += [0xec00 | ROWS[0], 0xeb00 | COLS[0], 0xee00 | len(LINE1)]   # row, first column, numbers
    a.br(0xb0, 'line')                      # bsr line
    a.w += [0x0009]
    a.w += [0xec00 | ROWS[1], 0xeb00 | COLS[1], 0xee00 | len(LINE2)]
    a.br(0xb0, 'line')
    a.w += [0x0009]
    a.lit(1, DIRTY)
    a.w += [0xe001, 0x2101]
    a.w += [0x68f6, 0x69f6, 0x6af6, 0x6bf6, 0x6cf6, 0x6df6, 0x6ef6, 0x4f26, 0x000b, 0x0009]
    # line: r9 = longs (advanced), r12 = dot row; r8 = column, r14 = numbers left, r13 = digits left, r11 = divisors
    a.label('line')
    a.w += [0x4f22, 0x68b3]                 # sts.l pr ; mov r11,r8 (column); r14 = numbers
    a.label('num')
    a.w += [0x6196, 0x4118, 0x4108]         # mov.l @r9+,r1 ; shll8 ; shll2  (ticks * 1024)
    a.lit(0, 28224)
    a.lit(3, ROM_DIV)
    a.w += [0x430b, 0x0009]                 # r0 = ticks * 1024 / 28224 = ms
    a.w += [0x6a03, 0x4a11]                 # mov r0,r10 ; cmp/pz r10
    a.br(0x89, 'pos')
    a.w += [0x6aab]                         # neg r10,r10   (the emulator's MTU counts down when started at reset; the hardware counts up)
    a.label('pos')
    a.lit(11, 0xdeadbeef)                   # divisor table (filled below)
    a.w += [0xed04]                         # mov #4,r13
    a.label('dig')
    a.w += [0x67b5, 0x677d, 0x6073, 0x61a3]  # mov.w @r11+,r7 ; extu.w r7,r7 ; mov r7,r0 ; mov r10,r1
    a.lit(3, ROM_DIV)
    a.w += [0x430b, 0x0009]                 # r0 = value / divisor
    a.w += [0x6603, 0x7630]                 # mov r0,r6 ; add #'0',r6
    a.w += [0x6073, 0x61a3]                 # mov r7,r0 ; mov r10,r1
    a.lit(3, ROM_MOD)
    a.w += [0x430b, 0x0009]                 # r0 = value % divisor
    a.w += [0x6a03]                         # mov r0,r10
    a.w += [0x6483, 0x65c3]                 # mov r8,r4 ; mov r12,r5
    a.lit(3, DRAW_CHAR)
    a.w += [0x430b, 0x7801]                 # jsr @r3 ; add #1,r8
    a.w += [0x4d10]                         # dt r13
    a.br(0x8b, 'dig')
    a.w += [0x6483, 0x65c3, 0xe620]         # space
    a.lit(3, DRAW_CHAR)
    a.w += [0x430b, 0x7801]
    a.w += [0x4e10]                         # dt r14
    a.br(0x8b, 'num')
    a.w += [0x4f26, 0x000b, 0x0009]
    code = bytearray(a.finish())
    tbl_at = org + len(code)
    tbl = b''.join(x.to_bytes(2, 'big') for x in (1000, 100, 10, 1))
    pos = code.find((0xdeadbeef).to_bytes(4, 'big'))
    assert pos >= 0
    code[pos:pos + 4] = tbl_at.to_bytes(4, 'big')
    return bytes(code) + tbl


def image_patches(img):
    rd = lambda a, n: int.from_bytes(img[a - BASE:a - BASE + n], 'big')
    assert rd(RESET_VECTOR, 4) == RESET_ENTRY
    out, at = [], ORG

    def place(code):
        nonlocal at
        here = at
        out.append((at - BASE, code))
        at += len(code) + (-len(code) % 16)
        return here

    out.append((RESET_VECTOR - BASE, place(reset_stub(at)).to_bytes(4, 'big')))
    for k, lit in enumerate(STARTUP_LITERALS + [MAIN_INIT_LITERAL]):
        out.append((lit - BASE, place(wrap_stub(at, rd(lit, 4), SLOTS + 4 * k)).to_bytes(4, 'big')))
    out.append((FLUSH_LITERAL - BASE, place(flush_stub(at, rd(FLUSH_LITERAL, 4), SLOTS + 4 * 7)).to_bytes(4, 'big')))
    draw_at = place(draw_routine(at))
    for lit in DRAW_LITERALS:
        out.append((lit - BASE, place(draw_stub(at, rd(lit, 4), draw_at)).to_bytes(4, 'big')))
    assert at <= 0x2b8000
    for off, data in out:
        if 0x2b7a00 <= off + BASE < 0x2b8000:
            assert all(b == 0xff for b in img[off:off + len(data)]), hex(off + BASE)
    return out


def apply(img):
    img = bytearray(img)
    for off, data in image_patches(bytes(img)):
        img[off:off + len(data)] = data
    return bytes(img)
