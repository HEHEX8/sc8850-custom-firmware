#!/usr/bin/env python3
"""SC-8850 のエフェクト DSP (富士通 MB87837「LSP」) の標本単位で正確な模型。gearmulator の参照用の
解釈器 (custom_chips/lsp/lsp_interpreter.h、lsp_program.h の解き方 / ERAM の番地) を移したもの。プログラムの
固定点を調べたり、マイクロコードの変更をエミュに入れる前に試したりするため。

    from lsp_sim import Lsp
    m = Lsp(words)                  # 384 個のプログラムの語 (24 ビット)、例えば xptrace の 'dumplsp' の像から
    m.load_state(ring, accs)        # 任意: xptrace の 'lspring' のダンプ (命令の見方)
    out = m.run(n, inL=0, inR=0)    # n 標本。[(outL, outR), ...] を返す (32 ビットの語、LSP の形)
"""
import struct

WORDS, SPLIT, RING, ERAM = 384, 192, 0x80, 0x10000
DELAY_SLOTS = 1        # 跳びの語の後でまだ動く命令の数 (実機: 1、第 85 回。純正のプログラムはどちらでも同じ結果)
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
    """ERAM の語 (20 ビットの単位、value >> 4): 実機では 16 ビットの浮動小数 (第 86 回)。14 ビットの符号つきの仮数、
    2 ビットの指数: 16 / 64 / 256 / 1024 の刻みのうち、仮数が -8192 .. 8191 に収まるいちばん小さいものへ切り捨てる"""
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
            o.writes = True              # 跳びの語も A = src * cc を書く (実機での読み戻し、第 85 回)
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
                o.imm = -1                # 実機 (第 89 回、lspprobe の組 17): 下位バイトの語の直後の即値は 0 を足す
            if p.op == 'mul' and p.mlow and o.op in ('mac', 'mul'):
                if p.imm:                 # 組 18: 即値つきの MUL の下位の後では、次の語はその即値を掛ける
                    o.imm = p.imm
                elif o.imm:               # ... リングの被演算子があれば、次の語の即値は 0 を読む
                    o.imm = -1
        # 跳ぶ跳びは、さらに DELAY_SLOTS 個の命令の後に着く (純正の跳びの形では実機で 1: 第 85 回、
        # LSP の読み戻しと Rhodes Multi の録音。2026-10-04 の 2 は Build 0005 の純正でない 0xc00f の跳びから来た。純正の
        # プログラムはどちらでも同じに動く)。源のない跳びの語 (0xc00f..、Build 0005 / 0016) は 2。
        # 跳びは最後の遅延スロットの語に付ける: その語が動いたら、pc は跳び先へ移る。
        for pc in range(1, WORDS):
            o = self.ins[pc]
            for k in (1, 2):              # 源のない跳びの語 (0xc0..、純正でない) は遅延スロットが 2 つ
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
        """ring_view: 命令の見方 (memOffs の順) の 128 個の値。'lspring' が書くとおり。"""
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
