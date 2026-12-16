#!/usr/bin/env python3
"""Measures the insertion-effect DSP (LSP, MB87837) of the module instruction by instruction (round 85): a test program
goes into the LSP through the custom firmware's LSPWRITE (30 0D, the stock write protocol), runs, and the ring is read back
with LSPDUMP (30 0C) and peek; the same messages run in the emulator (its ring read with xptrace 'lspring'). Each test
builds an input X from immediates, stores it to a work cell, runs the instruction under test and stores A (or B) to its
result cell; result cells are 4 apart from ring offset 0x20, so offsets 0x21-0x23 + 4k hold result k all pass long and
the hardware's one-read-a-sample dump (offsets two apart) sees each. Results 0 / last are markers.

    local/venv/bin/python tools/firmware/sc8850_lspprobe.py hw  [--set N]
    local/venv/bin/python tools/firmware/sc8850_lspprobe.py emu IMAGE.bin [--set N]
    local/venv/bin/python tools/firmware/sc8850_lspprobe.py both IMAGE.bin [--set N]     (the table side by side)

The module keeps the test program until an EFX setting changes or a GS reset (the tool ends with a GS reset).
Word fields (tools/dsp/lsp_dis.py): ii (opcode / store source / ERAM bits), rr (shift-5 bit, ring offset or immediate 1-4
= 1 << 7 / 12 / 17 / 22, or special: replace bit 0x20 and slot), cc (coefficient).
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402
import sc8850_lspdump as D  # noqa: E402

LSPWRITE = 13
BASE, LAST = 0x0a, 0x16f          # program slots (host 0x80 + slot); the framework (0-9, 0x170-) stays
RES0, RSTEP, NRES = 0x20, 4, 21   # result cells 0x20, 0x24, ... 0x70
MARK0, MARK1 = 0x123456, 0x2a5a5a
WORK = (0x08, 0x0c, 0x10, 0x14, 0x18)   # work cells (rotating use)


def sx(v):
    v &= 0xffffff
    return v - (1 << 24) if v & 0x800000 else v


# ---- word builders
def mac(m, cc, acc='A', replace=False, store=None, shift5=False, absv=False):
    """acc (+)= R[m] * cc / 2^(7|5); store 'A' / 'B' / 'Araw' writes that accumulator's history (3 back) to R[m] first."""
    op = 0xa0 if absv else ((0x20 if replace else 0) | (0x40 if acc == 'B' else 0))
    src = {None: 0, 'A': 0x08, 'B': 0x10, 'Araw': 0x18}[store]
    return ((op | src) << 16) | (((0x80 if shift5 else 0) | m) << 8) | (cc & 0xff)


def imm(k, cc, acc='A', replace=False):
    """acc (+)= (1 << (2 + 5k)) * cc >> 7, k = 1..4 (1 << 7 / 12 / 17 / 22)"""
    return mac(k, cc, acc, replace)


def special(slot, cc=0, src=None, replace=True, accB=False):
    s = {None: 0, 'A': 0x08, 'B': 0x10, 'Araw': 0x18}[src]
    return ((0xc0 | (0x20 if accB else 0) | s) << 16) | (((0x20 if replace else 0) | slot) << 8) | (cc & 0xff)


def fine(ucc, acc='A', replace=False):
    """imm50: acc (+)= (R[previous word's offset] * ucc >> 7) >> 8 (special slot 0x10 without a source)"""
    return special(0x10, ucc, None, replace, accB=(acc == 'B'))


def store(m, src='A'):
    return mac(m, 0, 'A', False, src)


def build(x, acc='A'):
    """words that leave x in acc: x = 32768 c4 + 1024 c3 + 32 c2 + c1 (the four immediates, |c| < 128)"""
    pre, r = [], x
    while abs(r) > 127 * 32768:          # beyond 4.16 M: whole 1 << 22 steps first
        c = 127 if r > 0 else -128
        pre.append(c)
        r -= c * 32768
    cs = []
    for unit in (32768, 1024, 32):
        c = round(r / unit)
        cs.append(c)
        r -= c * unit
    cs.append(r)
    assert all(-128 <= c <= 127 for c in cs), x
    ws = [imm(4, c, acc) for c in pre] + [imm(k, c, acc) for k, c in zip((4, 3, 2, 1), cs)]
    ws[0] |= (0x20 << 16)                # the first one replaces
    return ws


class Prog:
    def __init__(self):
        self.w, self.names, self.nres = [], [], 0

    def emit(self, *ws):
        self.w += list(ws)

    def pad(self, n=2):
        self.w += [0] * n

    def result(self, name, src='A'):
        """store src's history (3 back) to the next result cell; the caller pads before so the value is the one wanted"""
        self.w.append(store(RES0 + RSTEP * self.nres, src))
        self.names.append(name)
        self.nres += 1
        assert self.nres <= NRES

    def words(self):
        assert BASE + len(self.w) <= LAST + 1, len(self.w)
        return self.w + [0] * (LAST + 1 - BASE - len(self.w))


def marker(p, v):
    p.emit(*build(v))
    p.pad(2)
    p.result(f'marker {v:#x}')


def set0():
    """multiplies and rounding, imm50, MUL, jump words' accumulator writes, saturation, abs"""
    p = Prog()
    marker(p, MARK0)
    for x, cc, s5 in ((-1, 1, False), (-255, 1, False), (-129, -1, False), (1000001, -3, False), (-1000001, -3, False),
                      (-1000001, 0x7f, True), (-77, -128, True)):
        p.emit(*build(x))
        p.pad(2)
        p.emit(mac(WORK[0], cc, 'A', True, 'A', shift5=s5))            # R[w] <- x; A = R[w] * cc
        p.pad(2)
        p.result(f'x={x} * {cc}/{32 if s5 else 128}')
    for x, ucc in ((-1, 0x80), (-300, 0x80), (300, 0xc0)):
        p.emit(*build(x))
        p.pad(2)
        p.emit(mac(WORK[1], 0, 'A', True, 'A'), fine(ucc, replace=True))   # A = (x * ucc >> 7) >> 8
        p.pad(2)
        p.result(f'fine x={x} ucc={ucc:#x}')
    # MUL: coef1 = c (special 0x14 takes A's history), then A = R[w] * coef1.hi >> 7 (+ lo)
    for x, c in ((-1000, 0x7d2000), (1000, 0x7d2000), (-3, 0x123456)):
        p.emit(*build(c))
        p.pad(2)
        p.emit(special(0x14, 0, 'A', replace=False))
        p.emit(*build(x))
        p.pad(2)
        p.emit(mac(WORK[2], 0, 'A', True, 'A'))                             # R[w] <- x
        p.emit(0x80 << 16 | (WORK[2] << 8) | 0x09)                         # A = R[w] * coef1.hi >> 7 (replace)
        p.emit(0x80 << 16 | (WORK[2] << 8) | 0x41)                         # A += R[w] * coef1.lo >> 7
        p.pad(2)
        p.result(f'mul x={x} coef1={c:#x}')
    # jump words: A after jmp.neg A (src = A 3 back = x, cc = destination byte); dest = 2 words on (path unchanged)
    for x, form in ((34, 'negA'), (-34, 'negA'), (34, 'nonnegB')):
        p.emit(*build(x, 'B' if form.endswith('B') else 'A'))
        if form.endswith('B'):
            p.emit(*build(51))
        p.pad(2)
        here = BASE + len(p.w)
        dest = here + 2 + (here % 2)
        slot = 0x0d if form.startswith('neg') else 0x0e
        p.emit(special(slot, (dest + 0x80) // 2, 'B' if form.endswith('B') else 'A'))
        p.pad(dest - here - 1 + 2)
        p.result(f'A after jump {form} src={x}')
        if form.endswith('B'):
            p.result(f'B after jump {form} src={x} (3 back)', 'B')
    # saturation of the stored history: 2^23 + 5 stored saturated and raw
    p.emit(*build(4194304), imm(4, 0x7f), imm(1, 5))   # 4194304 + 4161536 + 5
    p.pad(2)
    p.result('ASat of 8355845')
    marker(p, MARK1)
    return p


def set1():
    """store / read timing, the same-word store + read, imm50 on its own, MUL hi / lo separately"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):                     # x into a fresh work cell (A's history stored), returns the cell
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    for d in (1, 2, 3):             # A = R[w] * 1.0 read d words after the store
        w = put(-5000 - d)
        p.pad(d - 1)
        p.emit(mac(w, 0x20, 'A', True, None, shift5=True))
        p.pad(2)
        p.result(f'read R[w] {d} after its store (x={-5000 - d})')
    p.emit(*build(-7007))           # store + read in one word
    p.pad(2)
    w = next(cells)
    p.emit(mac(w, 0x20, 'A', True, 'A', shift5=True))
    p.pad(2)
    p.result('one word: R[w] <- A (-7007); A = R[w] * 1.0')
    for x, ucc in ((-300, 0x80), (300, 0x80), (300, 0xc0), (300, 0x40), (-1000001, 0x80)):
        w = put(x)
        p.pad(3)
        p.emit(mac(w, 0, 'A', True), fine(ucc, replace=True))     # A = R[w] * 0; A = fine(R[w])
        p.pad(2)
        p.result(f'fine x={x} ucc={ucc:#x}')
    for x, c, lo in ((-1000, 0x7d2000, False), (-1000, 0x7d2000, True), (1000000, 0x400000, False), (1000000, 0x400000, True)):
        w = put(x)
        p.emit(*build(c))
        p.pad(2)
        p.emit(special(0x14, 0, 'A', replace=False))
        p.pad(3)
        p.emit(0x80 << 16 | (w << 8) | (0x41 if lo else 0x09) | (0x08 if lo else 0))   # replace (hi) / replace (lo)
        p.pad(2)
        p.result(f'mul {"lo" if lo else "hi"} x={x} coef1={c:#x}')
    marker(p, MARK1)
    return p


def set2():
    """stock forms only (special words carry rr bit 0x40): imm50 after a MAC on the same cell, coef1 + MUL, jumps"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    S = lambda slot, cc=0, src=None, acc='A': ((0xc0 | (0x20 if acc == 'B' else 0) | {None: 0, 'A': 8, 'B': 0x10, 'Araw': 0x18}[src]) << 16) | ((0x40 | slot) << 8) | (cc & 0xff)
    for x, cc, ucc in ((-300, 0x7f, 0xc0), (300, 0x7f, 0xc0), (-300, 0xff, 0x80), (300, 0xff, 0x80), (-1000001, 0x7f, 0xc0)):
        w = put(x)
        p.pad(3)
        p.emit(mac(w, cc, 'A', True), S(0x10, ucc))        # A = R[w] * cc / 128; A += fine (stock c050..)
        p.pad(2)
        p.result(f'stock blocker term x={x} cc={cc:#x} fine={ucc:#x}')
    for x, c in ((-1000, 0x7d2000), (1000000, 0x400000), (-3, 0x123456)):
        w = put(x)
        p.emit(*build(c))
        p.pad(2)
        p.emit(S(0x14, 0, 'A'))                             # coef1 A (stock c854..)
        p.pad(3)
        p.emit(0x80 << 16 | (w << 8) | 0x09, 0x80 << 16 | (w << 8) | 0x41)   # A = R[w] * coef1.hi >> 7; A += .lo
        p.pad(2)
        p.result(f'stock mul x={x} coef1={c:#x}')
    for x, form in ((34, 'negA'), (-34, 'negA'), (34, 'nonnegA'), (34, 'nonnegB')):
        acc = 'B' if form.endswith('B') else 'A'
        p.emit(*build(x, acc))
        if acc == 'B':
            p.emit(*build(51))
        p.pad(2)
        here = BASE + len(p.w)
        dest = here + 2 + (here % 2)
        p.emit(S(0x0d if form.startswith('neg') else 0x0e, (dest + 0x80) // 2, acc))
        p.pad(dest - here - 1 + 2)
        p.result(f'A after stock jump {form} src={x}')
    # does a special store its source to R[rr & 0x7f]? coef2 A (c855..) with A = 4321, then read R[0x55]
    p.emit(*build(4321))
    p.pad(2)
    p.emit(S(0x15, 0, 'A'))
    p.pad(1)
    p.emit(mac(0x55, 0x20, 'A', True, None, shift5=True))
    p.pad(2)
    p.result('R[0x55] after coef2 A (A = 4321)')
    marker(p, MARK1)
    return p


def set3():
    """abs MACs, accumulator range (beyond 24 bits), saturated / raw stores, MUL negate, B accumulator"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    W = lambda ii, w, cc, s5=False: (ii << 16) | (((0x80 if s5 else 0) | w) << 8) | (cc & 0xff)
    for x in (-1000, 1000):                                           # abs: A = |R[w] * -1.0|  (a0 .. 80)
        w = put(x)
        p.pad(1)
        p.emit(W(0xa0, w, 0x80))
        p.pad(2)
        p.result(f'abs(x * -1.0) x={x}')
    w = put(3000000)                                                  # A = x * -4.0 = -12 M (beyond 24 bits)
    p.pad(1)
    p.emit(W(0x20, w, 0x80, True))
    p.pad(2)
    p.result('ASat of 3 M * -4.0')
    p.result('ASat of 3 M * -4.0, one word later')
    p.emit(W(0x20, w, 0x80, True))
    p.pad(2)
    p.result('Araw of 3 M * -4.0', 'Araw')
    p.emit(W(0x20, w, 0x80, True), W(0x00, w, 0x7f, True))            # -12 M + 11.9 M: back in range?
    p.pad(2)
    p.result('3M * -4.0 + 3M * 3.97 (ASat)')
    p.emit(W(0x20, w, 0x80, True), W(0x00, w, 0x80, True), W(0x00, w, 0x80, True))   # -36 M
    p.pad(2)
    p.result('3M * -12 (ASat)')
    p.emit(W(0x20, w, 0x80, True), W(0x00, w, 0x80, True), W(0x00, w, 0x80, True))
    p.pad(2)
    p.result('3M * -12 (Araw)', 'Araw')
    w2 = put(-2000)
    p.pad(1)
    p.emit(W(0xa0, w, 0x80, True), W(0x00, w2, 0x20, True))          # abs(-12 M) + (-2000)
    p.pad(2)
    p.result('abs(3M * -4) - 2000')
    for x, c, cc in ((-1000, 0x7d2000, 0x0c), (-1000, 0x7d2000, 0x44), (1000000, 0x400000, 0x0c)):
        w = put(x)
        p.emit(*build(c))
        p.pad(2)
        p.emit(((0xc8) << 16) | (0x54 << 8))                          # coef1 A
        p.pad(3)
        p.emit(*build(777))
        p.emit(0x80 << 16 | (w << 8) | cc)
        p.pad(2)
        p.result(f'mul cc={cc:#x} x={x} coef1={c:#x} (A was 777)')
    w = put(-123456)                                                  # B: B = x * 0.5; B += x * 1.0 (shift5)
    p.pad(1)
    p.emit(W(0x60, w, 0x40), W(0x40, w, 0x20, True))
    p.pad(2)
    p.result('B = x/2 + x, x = -123456', 'B')
    marker(p, MARK1)
    return p


def set4():
    """MUL: does it matter what runs between the coefficient load and the MUL, and the negate flag?"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    for cc, between in ((0x09, False), (0x0c, False), (0x0d, False), (0x09, True), (0x0c, True), (0x08, True), (0x08, False)):
        w = put(1000000)
        p.emit(*build(0x400000))
        p.pad(2)
        p.emit((0xc8 << 16) | (0x54 << 8))                            # coef1 A
        p.pad(3)
        if between:
            p.emit(*build(777))
        p.emit(0x80 << 16 | (w << 8) | cc)
        p.pad(2)
        p.result(f'mul cc={cc:#04x} x=1e6 coef1=0x400000{" after A=777" if between else ""}')
    marker(p, MARK1)
    return p


def set5():
    """MUL cc bit 0: coef1 = 0x400000, coef2 = 0x200000 (both set), x = 1e6 or -1e6; the stock cc forms with bit 0 clear"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    p.emit(*build(0x400000))
    p.pad(2)
    p.emit((0xc8 << 16) | (0x54 << 8))                                # coef1 A = 0x400000
    p.emit(*build(0x200000))
    p.pad(2)
    p.emit((0xc8 << 16) | (0x55 << 8))                                # coef2 A = 0x200000 (both kept all pass)
    for cc, x, sh5 in ((0x08, 1000000, False), (0x0a, 1000000, False), (0x0e, 1000000, False), (0x0a, -1000000, False),
                       (0x0e, 1000000, True), (0x02, 1000000, False), (0x42, 1000000, False), (0x46, 1000000, False),
                       (0x0b, 1000000, False), (0x43, 1000000, False), (0x41, 1000000, False), (0x40, 1000000, False)):
        w = put(x)
        p.emit(*build(100))
        p.emit(0x80 << 16 | (((0x80 if sh5 else 0) | w) << 8) | cc)
        p.pad(2)
        p.result(f'mul cc={cc:#04x}{" s5" if sh5 else ""} x={x} (A was 100)')
    marker(p, MARK1)
    return p


def set6():
    """stock imm50 (c050..) after a zero-coefficient word: does it read R[previous offset] or the multiplier's last
    operand? A decoy MAC on B reads 7777 * 1.0 just before"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    decoy = put(-777700)
    FINE = lambda ucc: (0xc0 << 16) | (0x50 << 8) | ucc               # A += fine (stock form)
    for x, prev, ucc in ((300000, 'A = R*0', 0x80), (300000, 'A = R*0', 0xc0), (300000, 'A = 0; A += R*0', 0x80),
                         (300000, 'A = R*1/128', 0x80), (300000, 'A = #1<<22*0', 0x80), (300000, 'A = #1<<22*0', 0x20),
                         (300000, 'A = #1<<12*1', 0x80), (300000, 'A = R*0 no decoy', 0x80)):
        w = put(x)
        p.pad(3)
        if 'no decoy' not in prev:
            p.emit(mac(decoy, 0x20, 'B', True, None, shift5=True))  # B = decoy * 1.0 (multiplier operand -777700)
        if prev.startswith('A = R*0'):
            p.emit(mac(w, 0, 'A', True))
        elif prev == 'A = 0; A += R*0':
            p.emit(imm(1, 0, 'A', True), mac(w, 0, 'A', False))
        elif prev == 'A = R*1/128':
            p.emit(mac(w, 1, 'A', True))
        elif prev == 'A = #1<<22*0':
            p.emit(imm(4, 0, 'A', True))
        else:
            p.emit(imm(2, 1, 'A', True))
        p.emit(FINE(ucc))
        p.pad(2)
        p.result(f'fine {ucc:#04x} after "{prev}" (x={x})')
    marker(p, MARK1)
    return p


def ctrl_words(base):
    """six pad words whose ii bits 0-2 spell an ERAM base (3 bits each, the sixth only when odd)"""
    cs = [(base >> (3 * i)) & 7 for i in range(6)]
    assert cs[5] & 1 or cs[5] == 0
    return [c << 16 for c in cs]


def set7():
    """ERAM: X written every sample at base B (c850.. eram.write A, address from the six words after pc - 8), read back
    d samples later at base B + d (c8fa20: A = ERAM * 1.0, address from the six words after pc - 12)"""
    p = Prog()
    marker(p, MARK0)
    for k, (x, d) in enumerate(((123457, 1), (-123457, 1), (15, 1), (-15, 1), (-1, 1), (1, 1), (8388607, 1),
                                (-8388608, 1), (-123457, 7), (-123457, 300))):
        base = 0x1000 * (k + 1)
        p.emit(*build(x))                                   # A = x (4 words)
        p.emit(0, *ctrl_words(base), 0)                     # write start (pc - 8), six address words, pc - 1
        p.emit((0xc8 << 16) | (0x50 << 8))                  # eram.write A (A's history: x)
        p.emit(0, *ctrl_words(base + d), 0, 0, 0, 0, 0)     # read start (pc - 12), six address words, five more
        p.emit((0xc8 << 16) | (0xfa << 8) | 0x20)           # A = eram.read0 * 1.0
        p.pad(2)
        p.result(f'ERAM x={x} read {d} later')
    marker(p, MARK1)
    return p


def set8():
    """ERAM: how many samples until a write can be read back (d = 1..8), and long delays (size / aliasing): one write
    of x = -123457 at base 0, reads at 0 + d"""
    p = Prog()
    marker(p, MARK0)
    p.emit(*build(-123457))
    p.emit(0, *ctrl_words(0), 0)
    p.emit((0xc8 << 16) | (0x50 << 8))
    ds = (0, 1, 2, 3, 4, 5, 6, 8, 64, 300, 4096, 0x4001, 0x7ff1, 0x8001, 0xc001)
    for d in ds:
        p.emit(0, *ctrl_words(d), 0, 0, 0, 0, 0)
        p.emit((0xc8 << 16) | (0xfa << 8) | 0x20)
        p.pad(2)
        p.result(f'ERAM read base {d:#x} (x=-123457 at base 0)')
    marker(p, MARK1)
    return p


MARK_READ, MARK_WRITE = 2, 6             # the ii bits 0-2 of the word that starts an ERAM address (stock programs)


ERAM_TAIL = [0, 0, 0, 0, 0]


def eram_read(p, base, cc=0x20, replace=True, mark=MARK_READ):
    p.emit(mark << 16, *ctrl_words(base), *ERAM_TAIL)
    p.emit((0xc8 << 16) | (((0xe0 if replace else 0xc0) | 0x1a) << 8) | cc)   # A (+)= eram.read0 * 1.0 (shift 5)


def eram_write(p, base):
    """eram.write A at pc with the address words after pc - 8 (A's history 3 back is written)"""
    p.emit(MARK_WRITE << 16, *ctrl_words(base), 0)
    p.emit((0xc8 << 16) | (0x50 << 8))


def set9(tests=((0x1000, (1, 2, 3, 7, 300, 0x4000)), (0x9000, (1, 5)))):
    """ERAM addresses with moving data: a counter in ERAM (base B: v = read(B + 1) + 16 each sample, so the cell holds the
    sample count), then reads at B + d minus the counter: -16 d when the read sees the write of d samples ago"""
    p = Prog()
    marker(p, MARK0)
    c = 0x08
    for B, ds in tests:
        eram_read(p, B + 1)                    # A = v(t - 1)
        p.emit(imm(1, 16))                     # A += 16
        p.pad(2)
        p.emit(store(c))                       # R[c] <- v(t)
        eram_write(p, B)                       # ERAM[B] <- v(t)  (history: the same A)
        for d in ds:
            eram_read(p, B + d)
            p.emit(mac(c, 0x80, 'A'))          # A += R[c] * -1.0
            p.pad(2)
            p.result(f'ERAM base {B:#x} + {d}: read - counter (want {-16 * d})')
        c += 1
    marker(p, MARK1)
    return p


def set10(layout='emu', ds=(1, 2, 3, 5, 7, 8, 9, 16, 64, 513, 4097)):
    """ERAM read addresses, one counter (base 0x2000), reads at 0x2000 + d with the address digits placed per layout:
    'emu' = words pc-11 .. pc-6 (the emulator's rule), 'near' = pc-6 .. pc-1"""
    p = Prog()
    marker(p, MARK0)
    B, c = 0x2000, 0x08
    eram_read(p, B + 1)
    p.emit(imm(1, 16))
    p.pad(2)
    p.emit(store(c))
    eram_write(p, B)
    for d in ds:
        if layout == 'emu':
            eram_read(p, B + d)
        else:
            p.emit(MARK_READ << 16, 0, 0, 0, 0, 0, *ctrl_words(B + d))
            p.emit((0xc8 << 16) | (0xfa << 8) | 0x20)
        p.emit(mac(c, 0x80, 'A'))
        p.pad(2)
        p.result(f'{layout}: base +{d}: (read - counter) / -16')
    marker(p, MARK1)
    return p


def set13():
    """tap2+coef1 (d853..): coef1 = the raw A's low 10 bits << 13 (emulator); A = R[w] * coef1.hi >> 7 (+ .lo), R[w] = 2^20"""
    p = Prog()
    marker(p, MARK0)
    w = 0x08
    p.emit(*build(1 << 20))
    p.pad(2)
    p.emit(store(w))
    for f in (0, 1, 0x80, 0x1ff, 0x200, 0x3ff, 0x155):
        p.emit(*build((0x123 << 10) | f))
        p.pad(2)
        p.emit(0xd85300)                                  # tap2+coef1 Araw
        p.pad(3)
        p.emit(0x80 << 16 | (w << 8) | 0x09, 0x80 << 16 | (w << 8) | 0x41)
        p.pad(2)
        p.result(f'2^20 * coef1 from frac {f:#x}')
    marker(p, MARK1)
    return p


CASES14 = ((-5, 0x55, 0x86), (-4, 0x55, 0x86), (-2, 0x55, 0x86), (-1, 0x55, 0x86), (5, 0x55, 0x86), (-5, 0x55, None),
           (-1, 0x01, None), (-5, 0x7f, None), (-300, 0x55, 0x86), (-5, 0x00, 0x86), (-77, 0x55, 0x86))
CASES15 = tuple((x, 0, lo) for x, lo in ((-1, 0x86), (-2, 0x86), (-100, 0x86), (-244, 0x86), (-245, 0x86), (-300, 0x86),
                (-1000, 0x86), (-32768, 0x86), (-100000, 0x86), (1000, 0x86), (100000, 0x86), (-1, 0xff), (-1000, 0xff),
                (-100000, 0xff), (-1, 0x01), (-100000, 0x01), (-100000, 0x80), (100000, 0x80), (-2000000, 0x80)))
CASES21 = tuple((x, hi, None) for x, hi in ((-25, 0x7b), (-24, 0x7b), (-26, 0x7b), (-100, 0x7b), (-5, 0x55), (-25, 0x55),
                                             (-25, 0x7f), (-1, 0x7b), (25, 0x7b), (-25, 0x40), (-3, 0x7b), (-7, 0x70)))
CASES16 = tuple((x, 0x55, 0x86) for x in (-3, -6, -7, -8, -9, -10, -11, -12, -16, -64, -127, -128, -129, -200, -1000, -10000,
                                          -100000, 3, 4))


def set14(cases=None):
    """negative small values through hi + low-byte coefficient pairs (PH / Rotary's feedback filter 0x02a / 0x02b: 0x55 +
    low 0x86; its 0x02e: 0x7f), round 89: the emulator floors each product and sticks at -5, the hardware decays to 0"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    for x, hi, lo in cases or CASES14:
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        p.pad(3)
        p.emit(mac(w, hi, 'A', True))
        if lo is not None:
            p.emit(fine(lo) | 0x4000)           # the stock form c050.. (rr bit 0x40)
        p.pad(2)
        p.result(f'x={x} * hi {hi:#x}' + (f' + lo {lo:#x}' if lo is not None else ''))
    marker(p, MARK1)
    return p


SEQ17 = ((-20, 'imm'), (-20, 'mac+lo+imm'), (100, 'mac+lo+imm'), (-20, 'lo+imm'), (-20, 'imm2'), (-20, 'imm k3'),
         (-20, 'lo+0+imm'), (-20, 'lo+0+0+imm'), (-20, 'lo+immk2'), (-20, 'lo+immk4'), (-20, 'lo+mac'), (-20, 'lo0+imm'),
         (-20, 'imm+lo'), (-20, 'imm1+imm'))


def set17():
    """immediate adds after a low-byte word (round 89 bias words: PH / Rotary 0x01e-0x023 = A += R * -0.93, low byte 0x70,
    A += 1 << 7 * 4, -, store): x then the sequence, A's history stored 1 / 2 / 3 words after the add"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    for x, seq in SEQ17:
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        p.pad(3)
        p.emit(mac(w, 0x20, 'A', True, shift5=True))          # A = x
        if seq == 'imm':
            p.emit(imm(1, 4))
        elif seq == 'imm2':
            p.emit(imm(1, 4), imm(1, 4))
        elif seq == 'imm k3':
            p.emit(imm(2, 4))
        elif seq == 'lo+imm':
            p.emit(fine(0x70) | 0x4000, imm(1, 4))
        elif seq == 'lo+0+imm':
            p.emit(fine(0x70) | 0x4000, 0, imm(1, 4))
        elif seq == 'lo+0+0+imm':
            p.emit(fine(0x70) | 0x4000, 0, 0, imm(1, 4))
        elif seq == 'lo+immk2':
            p.emit(fine(0x70) | 0x4000, imm(2, 4))
        elif seq == 'lo+immk4':
            p.emit(fine(0x70) | 0x4000, imm(4, 4))
        elif seq == 'lo+mac':
            p.emit(fine(0x70) | 0x4000, mac(w, 0x20, shift5=True))
        elif seq == 'lo0+imm':
            p.emit(fine(0x00) | 0x4000, imm(1, 4))
        elif seq == 'imm+lo':
            p.emit(imm(1, 4), fine(0x70) | 0x4000)
        elif seq == 'imm1+imm':
            p.emit(imm(1, 0), imm(1, 4))
        else:
            p.emit(mac(w, 0x89), fine(0x70) | 0x4000, imm(1, 4))
        p.pad(2)
        p.result(f'x={x} {seq}')
    marker(p, MARK1)
    return p


def set18():
    """MUL write-back timing (round 89: an A = R[c] placed right after PH / Rotary's 0x044-0x046 MULs came out ~4096 high
    on the hardware): coef1 = c, x in a work cell, A = x * coef1.hi (+ .lo), then n zero words, then A = 5 (replace) and
    A += 3; A's history stored after"""
    p = Prog()
    marker(p, MARK0)
    c, x = 0x400000, 1000
    p.emit(*build(c))
    p.pad(2)
    p.emit(special(0x14, 0, 'A', replace=False))
    w = 0x08
    p.emit(*build(x))
    p.pad(2)
    p.emit(store(w))
    p.pad(3)
    for lo in (False, True):
        for gap in (0, 1, 2, 3):
            p.emit(0x80 << 16 | (w << 8) | 0x09)                   # A = R[w] * coef1.hi >> 7 (replace)
            if lo:
                p.emit(0x80 << 16 | (w << 8) | 0x41)               # A += R[w] * coef1.lo >> 7
            p.pad(gap)
            p.emit(imm(1, 5, replace=True), imm(1, 3))
            p.pad(2)
            p.result(f'mul{"+lo" if lo else ""}, {gap} gap, A = 5; A += 3')
    for gap in (0, 1, 2):                                          # the immediate-operand MUL of PH / Rotary 0x045 / 0x046
        p.emit(imm(1, 0, replace=True), 0x80 << 16 | (2 << 8) | 0x01, 0x80 << 16 | (2 << 8) | 0x41)
        p.pad(gap)
        p.emit(imm(1, 5, replace=True), imm(1, 3))
        p.pad(2)
        p.result(f'A = 0; A += #1<<12 * coef1 (hi, lo), {gap} gap, A = 5; A += 3')
    marker(p, MARK1)
    return p


def set19(srcs=('A',)):
    """ERAM write rounding from A (c850 00) and from B (d050 00) with small values (round 90: GTR Multi 3's 672 ms
    delay, written from B, holds -384 / -128 on the hardware where the emulator keeps -272): x written every sample at
    base, read back one sample later (the round 88 forms: start word with ERAM bits 6 / 2)"""
    p = Prog()
    marker(p, MARK0)
    k = 0
    for src in srcs:
        for x in (-272, -100, -17, -1, 17, 272, -1000, 3000):
            base = 0x0800 * (k + 1)
            k += 1
            p.emit(*build(x, src))
            p.pad(2)
            p.emit(MARK_WRITE << 16, *ctrl_words(base), 0)
            p.emit(((0xd0 if src == 'B' else 0xc8) << 16) | (0x50 << 8))      # eram.write A / B
            eram_read(p, base + 1)
            p.pad(2)
            p.result(f'ERAM write {src} x={x}')
    marker(p, MARK1)
    return p


SETS = {0: set0, 1: set1, 2: set2, 3: set3, 4: set4, 5: set5, 6: set6, 7: set7, 8: set8, 9: set9, 10: set10, 13: set13, 14: set14, 15: lambda: set14(CASES15), 16: lambda: set14(CASES16), 17: set17, 21: lambda: set14(CASES21), 18: set18, 19: set19, 20: lambda: set19(('B',)),
        11: lambda: set10('near'), 12: lambda: (globals().__setitem__('ERAM_TAIL', [0, 0, 0, 0x601e00, 0xe05000]), set10())[1]}


CONFIG = 0x3fff          # LSPWRITE address that writes the config register
WRAP_CONFIG = None       # (stop, run) config words around the program load, e.g. (0x1021, 0x1001); None = untouched


def messages(p):
    words = p.words()
    items = [(0x80 + BASE + k, w) for k, w in enumerate(words)]
    if WRAP_CONFIG:
        items = [(CONFIG, WRAP_CONFIG[0])] + items + [(CONFIG, WRAP_CONFIG[1])]
    out = []
    for i in range(0, len(items), 12):
        out.append(H.dt1(LSPWRITE, b''.join(H.sept(a, 2) + H.sept(w, 4) for a, w in items[i:i + 12])))
    return out


def gs_reset():
    return D.gs(0x40007f, [0])


def decode_hw(ring, n):
    """result k from the hardware dump (index i <-> offset 2i + c)"""
    idx = [i for i in range(128) if sx(ring[i]) == MARK0]
    if not idx:
        return None
    i0 = idx[0]
    off0 = 0x21 if len(idx) > 1 and (idx[1] - idx[0]) % 64 == 1 else 0x22
    out = []
    for k in range(n):
        lo = RES0 + RSTEP * k + 1
        for off in (lo, lo + 1, lo + 2):
            if (off - off0) % 2 == 0:
                out.append(sx(ring[(i0 + (off - off0) // 2) % 128]))
                break
    return out


def decode_sweep(vals, n):
    """result k from the sweep (address 0 read once a sample = the ring's offsets in turn, one a read): the cell written
    for result k (offset RES0 + 4k), counted from where marker 0's run starts; the other three cells of a result can be
    overwritten by special words (they store their source to R[rr & 0x7f] on the hardware)"""
    v = [sx(x) for x in vals]
    for i in range(1, len(v) - RSTEP * n):
        if v[i] == MARK0 and v[i - 1] != MARK0:
            return [v[i + RSTEP * k] for k in range(n)]
    return None


def efx_type(t):
    return D.gs(0x400300, [t >> 8, t & 0xff])


SETUP_TYPE = 0x0150     # Stereo Delay: the firmware sets the LSP's config to 0x1001 (ERAM on) for it; Thru gets 0x0001


def run_hw(p):
    H.talk([gs_reset(), efx_type(SETUP_TYPE)], listen=0.5)
    H.talk(messages(p), listen=0.5)
    H.talk([H.dt1(D.LSPDUMP, bytes([1]))], listen=0.5)
    vals = []
    for i in range(0, 512, 64):
        vals += D.P.peek_values(H.talk(D.peeks(512)[i // 4:(i + 64) // 4], listen=0.5)) or []
    H.talk([gs_reset()], listen=0.3)
    return decode_sweep(vals, p.nres) if len(vals) == 512 else None


def run_emu(p, image):
    import xp_probe as X
    import sc8850_bench as B
    import numpy as np
    roms = B.emu_roms(image)
    d = os.path.dirname(roms)
    lines = ['wait 320000', f'midip 0 {gs_reset().hex(" ")}', 'wait 16000', f'midip 0 {efx_type(SETUP_TYPE).hex(" ")}', 'wait 16000']
    lines += sum([[f'midip 0 {m.hex(" ")}', 'wait 1600'] for m in messages(p)], []) + ['wait 3200', f'lspring {d}/ring.bin']
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(d, 't')], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    r = np.fromfile(os.path.join(d, 'ring.bin'), np.int32)[:128]
    return [int(r[RES0 + RSTEP * k + 2]) for k in range(p.nres)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hw', 'emu', 'both'])
    ap.add_argument('image', nargs='?')
    ap.add_argument('--set', type=int, default=0)
    ap.add_argument('--config', help='stop,run config words around the load (hex), e.g. 1021,1001')
    a = ap.parse_args()
    global WRAP_CONFIG
    if a.config:
        WRAP_CONFIG = tuple(int(x, 16) for x in a.config.split(','))
    p = SETS[a.set]()
    hw = run_hw(p) if a.mode in ('hw', 'both') else None
    emu = run_emu(p, a.image) if a.mode in ('emu', 'both') else None
    for k, name in enumerate(p.names):
        h = hw[k] if hw else None
        e = emu[k] if emu else None
        flag = '' if h is None or e is None or h == e else '   <-- differs'
        print(f'{k:2d} {name:40s} hw {h if h is not None else "-":>10} emu {e if e is not None else "-":>10}{flag}')


if __name__ == '__main__':
    main()
