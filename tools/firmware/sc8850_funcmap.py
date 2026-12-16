#!/usr/bin/env python3
"""Function map of the SC-8850 firmware (internal SH7016 ROM at 0x000000, program flash at 0x200000):
recursive-descent discovery of code from the vector tables, BSR/JSR targets and code-pointer
tables; per function its extent, callees, callers, the literals it loads (ROM strings, RAM
variables, peripheral registers) and whether the coverage runs executed it.

    local/venv/bin/python tools/firmware/sc8850_funcmap.py ROMDIR local/analysis/funcmap.json [--coverage local/analysis/coverage.npz]

Control flow decoded here: BRA/BSR (disp12), BT/BF(/S) (disp8), JMP/JSR @Rn with Rn loaded by a
preceding MOV.L @(disp,PC),Rn (or MOVA/BRAF tables left as unresolved), RTS/RTE; delay slots
are honoured. Anything else falls through.
"""
import argparse
import json
import os
import re
import struct
from collections import defaultdict

INT_BASE, PROG_BASE = 0x000000, 0x200000


class Image:
    def __init__(self, romdir):
        self.int = open(os.path.join(romdir, 'sc8850_boot.bin'), 'rb').read()
        self.prog = open(os.path.join(romdir, 'sc8850_program.bin'), 'rb').read()
        self.data = open(os.path.join(romdir, 'sc8850_data.bin'), 'rb').read()

    def region(self, a):
        if 0 <= a < len(self.int):
            return self.int, a
        if PROG_BASE <= a < PROG_BASE + len(self.prog):
            return self.prog, a - PROG_BASE
        if 0xd00000 <= a < 0xd00000 + len(self.data):
            return self.data, a - 0xd00000
        return None, None

    def code(self, a):
        return (0 <= a < len(self.int)) or (PROG_BASE <= a < PROG_BASE + len(self.prog))

    def u16(self, a):
        b, o = self.region(a)
        return None if b is None or o + 1 >= len(b) else (b[o] << 8) | b[o + 1]

    def u32(self, a):
        h, l = self.u16(a), self.u16(a + 2)
        return None if h is None or l is None else (h << 16) | l

    def cstr(self, a):
        b, o = self.region(a)
        if b is None:
            return None
        e = b.find(b'\0', o, o + 64)
        s = b[o:e if e > 0 else o + 32]
        return s.decode('latin1') if 3 <= len(s) <= 40 and all(32 <= c < 127 for c in s) else None


def sx(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def classify(v):
    if 0x01000000 <= v < 0x01080000:
        return 'ram'
    if 0xffff8000 <= v or 0x00500000 <= v < 0x00700000 or 0x00a00000 <= v < 0x00a84000:
        return 'io'
    if 0xd00000 <= v < 0xf00000:
        return 'data'
    if v < 0x10000 or PROG_BASE <= v < PROG_BASE + 0x100000:
        return 'rom'
    return None


def explore(img, entry):
    """Instructions reachable from entry without leaving through RTS/RTE/JMP; returns
    (set of instruction addresses, calls [(site, target or None)], literal loads [(site, value)],
    tail jumps [target])."""
    seen, calls, lits, tails = set(), [], [], []
    work = [entry]
    while work:
        pc = work.pop()
        regs = {}
        while img.code(pc) and pc not in seen:
            w = img.u16(pc)
            if w is None:
                break
            seen.add(pc)
            hi = w >> 12
            n = (w >> 8) & 15
            nxt = pc + 2
            if hi == 0xd:                                 # MOV.L @(disp,PC),Rn
                la = ((pc + 4) & ~3) + (w & 0xff) * 4
                v = img.u32(la)
                if v is not None:
                    regs[n] = v
                    lits.append((pc, v))
            elif hi == 0x9:                               # MOV.W @(disp,PC),Rn
                regs.pop(n, None)
            elif w & 0xf0ff == 0x400b:                    # JSR @Rn
                calls.append((pc, regs.get(n)))
                seen.add(pc + 2)
                pc += 4
                continue
            elif w & 0xf0ff == 0x402b:                    # JMP @Rn
                if n in regs:
                    tails.append(regs[n])
                seen.add(pc + 2)
                break
            elif w == 0x000b or w == 0x002b:              # RTS / RTE
                seen.add(pc + 2)
                break
            elif hi == 0xb:                               # BSR
                calls.append((pc, pc + 4 + 2 * sx(w & 0xfff, 12)))
                seen.add(pc + 2)
                pc += 4
                continue
            elif hi == 0xa:                               # BRA
                seen.add(pc + 2)
                work.append(pc + 4 + 2 * sx(w & 0xfff, 12))
                break
            elif w >> 8 in (0x89, 0x8b, 0x8d, 0x8f):      # BT / BF / BT/S / BF/S
                work.append(pc + 4 + 2 * sx(w & 0xff, 8))
                if w >> 8 in (0x8d, 0x8f):
                    seen.add(pc + 2)
                    nxt = pc + 4
            elif w & 0xf0ff in (0x0023, 0x0003):          # BRAF / BSRF
                if w & 0xf0ff == 0x0023:
                    seen.add(pc + 2)
                    # compiler switch: MOVA @(d,PC),R0 a few words back, a table of 16-bit offsets
                    # from BRAF's pc + 4; read entries until the table runs into the first target
                    for back in range(2, 12, 2):
                        m = img.u16(pc - back)
                        if m is not None and m >> 8 == 0xc7:
                            tab = ((pc - back + 4) & ~3) + (m & 0xff) * 4
                            lim, k = None, 0
                            while k < 256:
                                o = img.u16(tab + 2 * k)
                                if o is None or (lim is not None and tab + 2 * k >= lim):
                                    break
                                t = pc + 4 + sx(o, 16)
                                if not img.code(t) or t & 1:
                                    break
                                work.append(t)
                                lim = t if lim is None else min(lim, t)
                                k += 1
                            break
                    break
            # any write to Rn invalidates a tracked literal (coarse: destination field n for most ops)
            elif hi in (0x6, 0x7, 0xe, 0x3, 0x2) or (hi == 0x0 and (w & 0xf) in (0x2, 0x9, 0xa, 0xc, 0xd, 0xe)):
                if hi != 0x2:
                    regs.pop(n, None)
            pc = nxt
    return seen, calls, lits, tails


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('romdir')
    ap.add_argument('out')
    ap.add_argument('--coverage')
    a = ap.parse_args()
    img = Image(a.romdir)

    entries = {}
    # vector tables: internal ROM at 0, program flash at 0x200000 (the boot ROM jumps through it)
    for base, name in ((0, 'int'), (PROG_BASE, 'prog')):
        for i in range(256):
            v = img.u32(base + 4 * i)
            if i != 1 and i != 3 and v is not None and img.code(v) and not v & 1:
                entries.setdefault(v, f'{name}_vector_{i}')
    # code-pointer tables: aligned words pointing into code at a typical prologue
    prologue = lambda v: img.u16(v) in (0x4f22,) or (img.u16(v) or 0) & 0xf00f == 0x2006 and (img.u16(v) or 0) & 0x0f00 == 0x0f00
    for base, size in ((0, len(img.int)), (PROG_BASE, len(img.prog))):
        for o in range(0, size - 3, 2):
            v = img.u32(base + o)
            if v and img.code(v) and not v & 1 and prologue(v):
                entries.setdefault(v, 'pointer')

    def build(seed_entries):
        funcs, queue = {}, list(seed_entries)
        while queue:
            e = queue.pop()
            if e in funcs:
                continue
            seen, calls, lits, tails = explore(img, e)
            funcs[e] = {'insns': seen, 'calls': calls, 'lits': lits, 'tails': tails}
            for _, t in calls:
                if t is not None and img.code(t) and t not in funcs:
                    queue.append(t)
                    entries.setdefault(t, 'call')
            for t in tails:
                if img.code(t) and t not in funcs:
                    queue.append(t)
                    entries.setdefault(t, 'tail')
        return funcs

    funcs = build(entries)
    # second pass: executed code no function reached (entries through tables this scan does not
    # resolve); a fragment inside an existing function's address span is merged into it
    if a.coverage:
        import numpy as np
        c = np.load(a.coverage)
        code = {x for f in funcs.values() for x in f['insns']}
        spans = sorted((min(f['insns']), max(f['insns']), e) for e, f in funcs.items() if f['insns'])
        import bisect
        starts = [sp[0] for sp in spans]
        extra = []
        for arr, base in ((c['intC'], 0), (c['progC'], PROG_BASE)):
            idx = np.flatnonzero(arr[::2]) * 2
            for i, x in enumerate(idx):
                ad = base + int(x)
                if ad in code or (i and idx[i - 1] == x - 2 and base + int(idx[i - 1]) not in code):
                    continue
                extra.append(ad)
        for ad in extra:
            if ad in code:
                continue
            seen, calls, lits, tails = explore(img, ad)
            j = bisect.bisect_right(starts, ad) - 1
            host = spans[j][2] if j >= 0 and spans[j][0] <= ad <= spans[j][1] + 0x200 else None
            if host is not None:
                h = funcs[host]
                h['insns'] |= seen
                h['calls'] += calls
                h['lits'] += lits
            else:
                entries.setdefault(ad, 'executed')
                funcs[ad] = {'insns': seen, 'calls': calls, 'lits': lits, 'tails': tails}
            code |= seen

    cov = None
    if a.coverage:
        import numpy as np
        c = np.load(a.coverage)
        cov = (c['intC'], c['progC'])

    def executed(addr):
        if cov is None:
            return None
        if addr < 0x10000:
            return bool(cov[0][addr])
        return bool(cov[1][addr - PROG_BASE])

    callers = defaultdict(set)
    for e, f in funcs.items():
        for site, t in f['calls']:
            if t is not None:
                callers[t].add(e)

    out = []
    for e in sorted(funcs):
        f = funcs[e]
        strs, ram, io, data = set(), set(), set(), set()
        for _, v in f['lits']:
            k = classify(v)
            if k == 'rom' or k == 'data':
                s = img.cstr(v)
                if s:
                    strs.add(s)
                elif k == 'data':
                    data.add(v)
            elif k == 'ram':
                ram.add(v)
            elif k == 'io':
                io.add(v)
        ins = sorted(f['insns'])
        ex = [executed(x) for x in ins] if cov else []
        out.append({'addr': f'{e:06x}', 'origin': entries.get(e), 'insns': len(ins), 'end': f'{ins[-1]:06x}' if ins else None,
                    'calls': sorted({f'{t:06x}' for _, t in f['calls'] if t is not None}),
                    'unresolvedCalls': sum(1 for _, t in f['calls'] if t is None),
                    'callers': sorted(f'{c:06x}' for c in callers.get(e, ())),
                    'strings': sorted(strs), 'ram': sorted(f'{v:08x}' for v in ram), 'io': sorted(f'{v:08x}' for v in io),
                    'dataRom': sorted(f'{v:06x}' for v in data),
                    'executedFraction': round(sum(ex) / len(ex), 3) if ex else None})
    code_bytes = {x for f in funcs.values() for x in f['insns']}
    summary = {'functions': len(out), 'codeBytesFound': 2 * len(code_bytes),
               'intRomCode': 2 * sum(1 for x in code_bytes if x < 0x10000),
               'progRomCode': 2 * sum(1 for x in code_bytes if x >= PROG_BASE)}
    if cov is not None:
        summary['executedFunctions'] = sum(1 for f in out if f['executedFraction'])
        summary['neverExecutedFunctions'] = sum(1 for f in out if f['executedFraction'] == 0)
    json.dump({'summary': summary, 'functions': out}, open(a.out, 'w'), indent=1)
    print(json.dumps(summary))


if __name__ == '__main__':
    main()
