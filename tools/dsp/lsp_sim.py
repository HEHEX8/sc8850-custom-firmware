#!/usr/bin/env python3
"""Sample-exact model of the SC-8850 effect DSP (Fujitsu MB87837 "LSP"), a port of gearmulator's reference
interpreter (custom_chips/lsp/lsp_interpreter.h, lsp_program.h decode / ERAM addressing). For studying a
program's fixed points and trying microcode changes before they go into the emulator.

    from lsp_sim import Lsp
    m = Lsp(words)                  # 384 program words (24 bit), e.g. from an xptrace 'dumplsp' image
    m.load_state(ring, accs)        # optional: an xptrace 'lspring' dump (instruction view)
    out = m.run(n, inL=0, inR=0)    # n samples; returns [(outL, outR), ...] (32-bit words, LSP format)
"""
import struct

WORDS, SPLIT, RING, ERAM = 384, 192, 0x80, 0x10000
DELAY_SLOTS = 1        # instructions after a jump word that still run (hardware: 1, round 85; the stock programs give the same either way)
J_NEG, J_NONNEG, J_ALWAYS, S_WLATCH, S_TAP, S_C1, S_C2, S_OUT, S_RD0, S_IN = 0x0d, 0x0e, 0x0f, 0x10, 0x13, 0x14, 0x15, 0x18, 0x1a, 0x1e


def s8(x):
    return x - 256 if x & 0x80 else x


def clamp24(v):
    return 0x7fffff if v > 0x7fffff else (-0x800000 if v < -0x800000 else v)


def sext24(x):
    x &= 0xffffff
    return x - 0x1000000 if x & 0x800000 else x


def to32(v):
    v &= 0xffffffff
    return v - 0x100000000 if v & 0x80000000 else v


class Ins:
    __slots__ = ('word', 'ii', 'rr', 'cc', 'op', 'src', 'mem', 'scaler', 'imm', 'writes', 'accB', 'replace', 'abs', 'zero',
                 'mlow', 'mneg', 'mc2', 'mzero', 'slot', 'imm50', 'prevMem', 'jump', 'dest', 'eread', 'ewrite', 'etap', 'ebase')


def eram_store(v):
    """the ERAM word (in 20-bit units, value >> 4): a 16-bit float on the hardware (round 86), 14-bit signed mantissa,
    2-bit exponent: floored to steps of 16 / 64 / 256 / 1024, the smallest whose mantissa fits -8192 .. 8191"""
    for s in (4, 6, 8, 10):
        m = v >> s
        if -8192 <= m <= 8191:
            return m << (s - 4)
    return (-8192 if v < 0 else 8191) << 6


def decode(w):
    o = Ins()
    o.word, o.ii, o.rr, o.cc = w, (w >> 16) & 0xff, (w >> 8) & 0xff, s8(w & 0xff)
    o.op, o.src, o.writes, o.accB, o.replace, o.abs, o.zero = None, None, False, False, False, False, False
    o.mlow = o.mneg = o.mc2 = o.mzero = o.imm50 = False
    o.slot = o.prevMem = o.dest = o.ebase = 0
    o.jump = None
    o.eread = o.ewrite = o.etap = False
    o.mem, o.scaler, o.imm = o.rr & 0x7f, (5 if o.rr & 0x80 else 7), 0
    if w == 0:
        return o
    o.src = {0x08: 'A', 0x10: 'B', 0x18: 'R'}.get(o.ii & 0x18)
    if 1 <= o.mem <= 4:
        o.imm = 2 + o.mem * 5
    opc = o.ii & 0xe0
    if opc == 0x80:
        o.op = 'mul'
        o.mlow, o.accB, o.mneg = bool(o.cc & 0x40), bool(o.cc & 0x10), bool(o.cc & 0x04)
        o.replace = bool(o.cc & 0x08) and not o.mlow
        o.mc2, o.mzero, o.writes = bool(o.cc & 0x02), o.cc == 0, True
    elif opc in (0xc0, 0xe0):
        o.op = 'sp'
        o.accB, o.replace, o.slot = bool(o.ii & 0x20), bool(o.rr & 0x20), o.rr & 0x1f
        o.imm50 = o.src is None and o.slot == S_WLATCH
        if o.slot in (S_OUT, S_IN, J_NEG, J_NONNEG, J_ALWAYS) or S_RD0 <= o.slot <= S_RD0 + 3 or o.imm50:
            o.writes = True              # a jump word writes A = src * cc too (hardware readback, round 85)
    else:
        o.op = 'mac'
        o.abs = opc == 0xa0
        o.replace = bool(o.ii & 0x20) or o.abs
        o.accB, o.writes = bool(o.ii & 0x40), True
    if o.writes and o.op != 'mul' and not o.replace and o.cc == 0:
        o.zero, o.writes = True, False
    return o


class Lsp:
    def __init__(self, words):
        self.words = list(words) + [0] * (WORDS - len(words))
        self.cache()
        self.ring = [0] * RING
        self.eram = [0] * ERAM
        self.accs = [0] * 6
        self.pos = self.epos = 0
        self.c1 = self.c2 = self.tapOffs = self.ereadv = self.wlatch = 0
        self.pending = False

    def cache(self):
        w = self.words
        self.ins = [decode(x & 0xffffff) for x in w]
        for pc in range(1, WORDS):
            self.ins[pc].prevMem = self.ins[pc - 1].mem
            o, p = self.ins[pc], self.ins[pc - 1]
            if p.imm50 and o.imm and o.op in ('mac', 'mul'):
                o.imm = -1                # hardware (round 89, lspprobe set 17): an immediate right after a low-byte word adds 0
            if p.op == 'mul' and p.mlow and o.op in ('mac', 'mul'):
                if p.imm:                 # set 18: after a MUL lo with an immediate, the next word multiplies that immediate
                    o.imm = p.imm
                elif o.imm:               # ... with a ring operand, the next word's immediate reads 0
                    o.imm = -1
        # a taken jump lands after DELAY_SLOTS more instructions (1 on the hardware for the stock jump forms: round 85,
        # LSP readback and Rhodes Multi takes; the 2 of 2026-10-04 came from Build 0005's non-stock 0xc00f jump; the stock
        # programs behave the same either way); a jump word without a source (0xc00f.., Build 0005 / 0016) has 2.
        # The jump is attached to the last delay-slot word: when that word has run, pc moves to the target.
        for pc in range(1, WORDS):
            o = self.ins[pc]
            for k in (1, 2):              # a jump word without a source (0xc0.., non-stock) has two delay slots
                p = self.ins[pc - k] if pc >= k else None
                if p is None or p.op != 'sp' or p.slot not in (J_NEG, J_NONNEG, J_ALWAYS):
                    continue
                if k != (2 if DELAY_SLOTS == 2 or p.src is None else 1):
                    continue
                break
            else:
                continue
            dest = ((p.cc & 0xff) << 1) - 0x80
            if dest == pc - k:
                continue
            o.jump, o.dest = {J_NEG: 'neg', J_NONNEG: 'nonneg', J_ALWAYS: 'always'}[p.slot], dest
        for pc in range(WORDS):
            self._eram(pc)

    def _is_wstart(self, pc):
        o = self.ins[pc]
        return o.op == 'sp' and o.src is None and o.slot == S_WLATCH and (self.words[pc] >> 16) & 7 != 0

    def _eram(self, pc):
        o = self.ins[pc]
        if o.op != 'sp' or o.src is None:
            return
        rd, wr = S_RD0 <= o.slot <= S_RD0 + 3, o.slot == S_WLATCH
        if not rd and not wr:
            return
        start = pc - (8 if wr else 12)
        if start < 0:
            return
        if wr and start >= 1 and not self._is_wstart(start) and self._is_wstart(start - 1):
            start -= 1
        ctrl = lambda i: (self.words[start + i] >> 16) & 7
        tap = (ctrl(0) & 6) == 4
        base = 0
        for i in range(1, 7):
            incr = (ctrl(i) << ((i - 1) * 3)) & 0xffff
            if tap:
                incr = 1 if (ctrl(i) == 2 and i == 1) else 0
            if i < 6 or ctrl(i) & 1:
                base += incr
        o.eread, o.ewrite, o.etap, o.ebase = rd, wr, tap, base & 0xffff

    def rr(self, m):
        return self.ring[(m + self.pos) & 0x7f]

    def wr(self, m, v):
        self.ring[(m + self.pos) & 0x7f] = v

    def load_state(self, ring_view, accs=None):
        """ring_view: 128 values in instruction view (memOffs order) as 'lspring' writes them."""
        self.pos = 0
        self.ring = list(ring_view)
        if accs is not None:
            self.accs = list(accs)

    @staticmethod
    def read_lspring(path):
        v = struct.unpack('<134i', open(path, 'rb').read())
        return list(v[:128]), list(v[128:])

    @staticmethod
    def read_dumplsp(path):
        b = open(path, 'rb').read()
        return [int.from_bytes(b[3 * a:3 * a + 3], 'big') for a in range(0x80, 0x200)]

    def step(self, inL=0, inR=0):
        a, ins = self.accs, self.ins
        audio_in, out, outR = inR, 0, 0
        pred = self.pending
        pc = total = 0
        while pc < WORDS and total < WORDS:
            i = ins[pc]
            if i.eread:
                addr = (self.epos + i.ebase + (self.tapOffs if i.etap else 0)) & 0xffff
                self.ereadv = to32((self.eram[addr] & 0xffffffff) << 4)
            newA, newB = a[2], a[5]
            if i.op is not None:
                src = 0
                if i.src == 'A':
                    src = clamp24(a[0])
                elif i.src == 'B':
                    src = clamp24(a[3])
                elif i.src == 'R':
                    src = sext24(a[0])
                live = newB if i.accB else newA
                cc = i.cc
                dest = live
                if i.op == 'mac':
                    if i.src is not None:
                        self.wr(i.mem, src)
                    incr = 0 if i.imm < 0 else ((cc << i.imm) >> i.scaler) if i.imm else ((self.rr(i.mem) * cc) >> i.scaler)
                    dest = incr if i.replace else live + incr
                    if i.abs and dest < 0:
                        dest = -dest
                    dest = to32(dest)
                elif i.op == 'mul':
                    opB = self.c2 if i.mc2 else self.c1
                    opB = (opB & 0xffff) >> 9 if i.mlow else opB >> 16
                    if i.src is not None:
                        self.wr(i.mem, src)
                    opA = 0 if i.imm < 0 else (1 << i.imm) if i.imm else self.rr(i.mem)
                    res = 0 if i.mzero else opA * opB
                    res >>= i.scaler + (7 if i.mlow else 0)
                    if i.mneg:
                        res = -res
                    if not i.replace:
                        res += clamp24(live)
                    dest = to32(res)
                elif i.op == 'sp':
                    if i.imm50:
                        ucc = cc & 0xff
                        incr = (self.rr(i.prevMem) * ucc) >> 7
                        if 1 <= i.prevMem <= 4:
                            incr = ucc << ((i.prevMem - 1) * 5)
                        incr >>= 1 + i.scaler
                        dest = to32(incr if i.replace else live + incr)
                    else:
                        s = i.slot
                        if s == J_NEG:
                            pred = src < 0
                        elif s == J_NONNEG:
                            pred = src >= 0
                        elif s == J_ALWAYS:
                            pred = True
                        elif s == S_WLATCH:
                            self.wlatch = src
                        elif s == S_TAP:
                            if i.src == 'R':
                                self.tapOffs = a[0] >> 10
                                self.c1 = (a[0] & 0x3ff) << 13
                        elif s == S_C1:
                            self.c1 = src
                        elif s == S_C2:
                            self.c2 = src
                        elif s == S_OUT:
                            out = src
                            self.wr(0x78, src)
                        elif S_RD0 <= s <= S_RD0 + 3:
                            src = self.ereadv
                            self.wr(0x60 + s, src)
                        elif s == S_IN:
                            if pc >= SPLIT:
                                audio_in = inL
                            src = audio_in
                            self.wr(0x7e, src)
                        if i.writes:
                            incr = (src * cc) >> i.scaler
                            dest = to32(incr if i.replace else live + incr)
                if i.writes:
                    if i.accB:
                        newB = dest
                    else:
                        newA = dest
            a[0], a[1], a[2] = a[1], a[2], newA
            a[3], a[4], a[5] = a[4], a[5], newB
            if i.ewrite:
                self.eram[(self.epos + i.ebase) & 0xffff] = eram_store(self.wlatch)
            if i.jump and pred:
                pc = i.dest - 1
                pred = False
            if i.op == 'sp' and i.slot == S_OUT and pc < SPLIT:
                outR = out
            pc += 1
            total += 1
        self.pending = pred
        self.pos = (self.pos - 1) & 0x7f
        self.epos = (self.epos - 1) & 0xffff
        return out, outR

    def run(self, n, inL=0, inR=0):
        return [self.step(inL, inR) for _ in range(n)]
