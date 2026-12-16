#!/usr/bin/env python3
"""Re-schedule a stretch of an EFX (LSP) program so that a DC-blocker correction fits inline (docs/LSP再配置ビルド検討.md, stage 1).

The correction is the one lsp_fixsearch.py places in scattered free words: "if R[y] < 0 then R[s] += 2" at the end of the
pass (the oracle). Here it is one contiguous piece, scheduled together with the program's own instructions of a region:

    g  T = R[y]           f1 V = 2           f2 V += R[s]
    J  jmp.nonneg T -> D  (J+1: delay slot, any word)   J+2: R[s] <- V (skipped when taken)   [pad]   D (even)

The scheduler fills the region's slots left to right. Fixed in place: the firmware's parameter slots, ERAM transfers,
audio in / out, jumps, and every word outside the region. Bits 16-18 (ERAM address digits) are a positional layer: every
slot keeps its digits, whatever word lands there. Rules kept for each placed word (decode from lsp_sim):
  - ring cells, c1 / c2 / tap: the original order of every pair of accesses where one writes;
  - accumulators: a source read (A / B / raw A) sees the accumulator after slot t-3, an accumulate sees it after t-1;
    both must see the same producing word as in the stock program;
  - imm50: the word before must carry the same memory field; write-start detection (pc-8 / pc-9 of an ERAM write) kept;
  - skipped words (the store, the pad) outside every ERAM window (the hardware takes the window in executed order).
Every schedule found is judged by lsp_sim: stock + ideal correction (oracle) == relaid image, random input / ring / ERAM.

    local/venv/bin/python tools/dsp/lsp_relayout.py 63 --fix 16,10 [--pre 76,32,B,A,15b,167,169,16a,16c,16e]
        [--from 16] [--to 15a] [--width 24,32,40] [--nodes 50000] [--found 3] [--out img.json]
"""
import argparse
import json
import os
import random
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'custom'))
import lsp_blockfix as B  # noqa: E402
from lsp_sim import (Lsp, decode, J_NEG, J_NONNEG, J_ALWAYS, S_WLATCH, S_TAP, S_C1, S_C2, S_OUT, S_RD0,  # noqa: E402
                     S_IN, WORDS)

DIG = 0x070000


def zero(x):
    return (x & ~DIG & 0xffffff) == 0


def is_wstart(x):
    o = decode(x & 0xffffff)
    return o.op == 'sp' and o.src is None and o.slot == S_WLATCH and (x & DIG) != 0


def is_eram(w):
    """an ERAM transfer (lsp_sim marks them only when a whole image is loaded): a read slot, or the write latch with a source"""
    o = decode(w & 0xffffff)
    return o.op == 'sp' and o.src is not None and (S_RD0 <= o.slot <= S_RD0 + 3 or o.slot == S_WLATCH)


def effects(w, prev_mem):
    """(reads, writes, delayed-read acc, live-read acc, written acc) of one word; resources are strings."""
    o = decode(w & 0xffffff)
    rd, wr = set(), set()
    if o.op is None:
        return rd, wr, None, None, None
    dacc = {'A': 'A', 'R': 'A', 'B': 'B'}.get(o.src)
    if o.op == 'sp' and (S_RD0 <= o.slot <= S_RD0 + 3 or o.slot == S_IN or (o.slot == S_TAP and o.src != 'R')):
        dacc = None                 # the source is replaced by the ERAM / audio word (S_TAP uses raw A only)
    acc = 'B' if o.accB else 'A'
    live = acc if (o.writes and not o.replace) else None
    wacc = acc if o.writes else None
    if o.op in ('mac', 'mul'):
        if o.src is not None:
            wr.add('r%02x' % o.mem)
        if not o.imm:
            rd.add('r%02x' % o.mem)
        if o.op == 'mul':
            rd.add('c2' if o.mc2 else 'c1')
    else:
        s = o.slot
        if o.imm50:
            if not (1 <= prev_mem <= 4):
                rd.add('r%02x' % prev_mem)
        elif s in (J_NEG, J_NONNEG, J_ALWAYS):
            wr.add('pred')
        elif s == S_TAP:
            wr |= {'tap', 'c1'}
        elif s == S_C1:
            wr.add('c1')
        elif s == S_C2:
            wr.add('c2')
        elif s == S_OUT:
            wr.add('r78')
        elif S_RD0 <= s <= S_RD0 + 3:
            wr.add('r%02x' % (0x60 + s))
        elif s == S_IN:
            wr.add('r7e')
        if is_eram(w):
            rd |= {'eram', 'tap'}           # (the tap offset matters only for a tap read; kept for every transfer)
            wr.add('eram')
    return rd, wr, dacc, live, wacc


class Item:
    def __init__(self, name, word, pc=None):
        self.name, self.word, self.pc = name, word, pc     # pc: stock slot (None for a correction word)
        self.rd = self.wr = set()
        self.dacc = self.live = self.wacc = None
        self.dprod = self.lprod = None                    # required producers (item names; None = none in the pass)
        self.prev_mem = None                              # imm50: required memory field of the word before
        self.preds = set()
        self.maybe = False                                # a parameter slot whose coefficient may be 0 (then no write)


def last_after(state, it):
    """producer state of an accumulator: (last word that surely writes it, words after it that may write it)"""
    d, ms = state
    return (d, ms + (it.name,)) if it.maybe else (it.name, ())


def param_ccs(n):
    """{slot: set of coefficient bytes} the firmware writes into program n (local/analysis/lsp_params.json)"""
    idx = json.load(open(os.path.join(B.LSPDIR, 'index.json')))['programs']
    types = [u['type'] for p in idx if p['program'] == n for u in p['usedBy']]
    P = json.load(open(os.path.join(B.ROOT, 'local', 'analysis', 'lsp_params.json')))
    out = {}
    for t in types:
        for v in P.get(t, {}).get('params', {}).values():
            for c in v['coefficients']:
                out.setdefault(int(c['slot'], 16), set()).update(x & 0xff for x in c['cc'])
    return out


def producers(seq, acc_of):
    """For a layout seq (list of item or None per slot 0..WORDS-1): name of the last writer of each acc at or before t."""
    last = {'A': (None, ()), 'B': (None, ())}
    out = []
    for it in seq:
        if it is not None and it.wacc:
            last[it.wacc] = last_after(last[it.wacc], it)
        out.append(dict(last))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('prog', type=int)
    ap.add_argument('--fix', required=True, help='y,s (hex ring cells during the pass, as lsp_fixsearch)')
    ap.add_argument('--pre', help='a placed correction "y,s,T,V,g,f1,f2,J,S,dest" (lsp_fixsearch PRE)')
    ap.add_argument('--from', dest='lo', default=None)
    ap.add_argument('--to', dest='hi', default=None)
    ap.add_argument('--width', default='24,32,40')
    ap.add_argument('--nodes', type=int, default=50000)
    ap.add_argument('--found', type=int, default=3)
    ap.add_argument('--samples', type=int, default=1800)
    ap.add_argument('--out')
    ap.add_argument('--base', help='a result of an earlier run (--out): its image is the start, its region stays fixed')
    a = ap.parse_args()
    yc, sc = (int(x, 16) for x in a.fix.split(','))

    nn, name, w = [p for p in B.programs() if p[0] == a.prog][0]
    fw = B.framework()
    prot = B.protected(a.prog)
    ccs = {k: v for k, v in param_ccs(a.prog).items() if B.BASE <= k <= B.LAST}
    prog = [0] * (B.LAST + 1)
    prog[B.BASE:B.BASE + len(w)] = w
    pre = None
    fixed_extra = set()
    if a.pre:
        f = a.pre.split(',')
        pre = (int(f[0], 16), int(f[1], 16), f[2], f[3]) + tuple(int(x, 16) for x in f[4:])
        prog = place(prog, *pre)
        fixed_extra = {x for x in pre[4:] if x is not None}
        fixed_extra |= set(range(pre[7], pre[9]))            # J .. dest: the jump, its delay slot, the skipped words
    others = []                                               # corrections already in the image (oracle pairs)
    if a.base:
        r = json.load(open(a.base))[0]
        prog = [0] * B.BASE + [int(x, 16) for x in r['program']]
        fixed_extra |= set(range(r['lo'], r['hi']))
        others = [tuple(x) for x in r.get('fixes', [])]
    full = B.full(prog[B.BASE:], fw)                         # 384 words: head 0-9, program, framework 0x170-
    dig = [x & DIG for x in full]

    # windows of ERAM transfers (static: no jumps inside any window in these programs)
    L0 = Lsp(full)
    acc_pcs = [pc for pc, o in enumerate(L0.ins) if o.eread or o.ewrite]
    win = set()
    wstart_pos = set()
    for pc in acc_pcs:
        win |= set(range(pc - (12 if L0.ins[pc].eread else 8) - 1, pc + 1))
        if L0.ins[pc].ewrite:
            wstart_pos |= {pc - 8, pc - 9}

    def anchored(pc):
        x = full[pc]
        if pc < B.BASE or pc > B.LAST or pc in prot or pc in fixed_extra:
            return True
        if zero(x):
            return False
        o = decode(x & 0xffffff)
        if is_eram(x):
            return True
        if o.op == 'sp' and o.slot in (J_NEG, J_NONNEG, J_ALWAYS, S_OUT, S_IN) and not o.imm50:
            return True
        return False

    # stock items and their required producers / order
    items = {}
    seq0 = []
    for pc in range(WORDS):
        x = full[pc]
        if zero(x):
            seq0.append(None)
            continue
        it = Item('p%03x' % pc, x, pc)
        pm = decode(full[pc - 1] & 0xffffff).mem if pc else 0
        it.rd, it.wr, it.dacc, it.live, it.wacc = effects(x, pm)
        vals = ccs.get(pc, set()) | {x & 0xff}
        if pc in ccs and 0 in vals and len(vals) > 1:
            o1 = decode((x & ~0xff | 1) & 0xffffff)
            if o1.op != 'mul' and o1.writes and not o1.replace:
                it.maybe = True
                _, _, _, it.live, it.wacc = effects(x & ~0xff | 1, pm)
        o = decode(x & 0xffffff)
        if o.op == 'sp' and o.imm50:
            it.prev_mem = pm
        items[it.name] = it
        seq0.append(it)
    prod0 = producers(seq0, None)
    for pc, it in enumerate(seq0):
        if it is None:
            continue
        if it.dacc:
            it.dprod = prod0[pc - 3][it.dacc] if pc >= 3 else (None, ())
        if it.live:
            it.lprod = prod0[pc - 1][it.live] if pc >= 1 else (None, ())

    def order_preds(region_items, all_seq):
        """for each region item: the names of items (anywhere) that must come before it."""
        names = [it.name for it in all_seq if it is not None]
        pos = {it.name: k for k, it in enumerate([i for i in all_seq if i is not None])}
        lst = [i for i in all_seq if i is not None]
        res = {}
        for it in region_items:
            k = pos[it.name]
            pr = set()
            for j in range(k):
                q = lst[j]
                if (it.wr & (q.rd | q.wr)) or (it.rd & q.wr):
                    pr.add(q.name)
            res[it.name] = pr
        return res, names

    # correction items (T, V)
    def fix_items(T, V):
        ys, ss = 'r%02x' % yc, 'r%02x' % sc
        g = Item('g', (0x20 | (0x40 if T == 'B' else 0)) << 16 | (0x80 | yc) << 8 | 0x20)
        f1 = Item('f1', (0x20 | (0x40 if V == 'B' else 0)) << 16 | 0x0102)
        f2 = Item('f2', (0x40 if V == 'B' else 0) << 16 | (0x80 | sc) << 8 | 0x20)
        J = Item('J', 0xd06e00 if T == 'B' else 0xc86e00)              # destination byte filled when placed
        S = Item('S', (0x10 if V == 'B' else 0x08) << 16 | sc << 8)
        g.rd, g.wr, g.wacc = {ys}, set(), T
        f1.rd, f1.wr, f1.wacc = set(), set(), V
        f2.rd, f2.wr, f2.live, f2.wacc, f2.lprod = {ss}, set(), V, V, ('f1', ())
        J.rd, J.wr, J.dacc, J.dprod, J.wacc = set(), {'pred'}, T, ('g', ()), 'A'
        S.rd, S.wr, S.dacc, S.dprod = set(), {ss}, V, ('f2', ())
        return [g, f1, f2, J, S], ys, ss

    # every program access of y (writes) / s (any) must be before the correction: the region must start after them
    ys, ss = 'r%02x' % yc, 'r%02x' % sc
    last_y = max([it.pc for it in seq0 if it and ys in it.wr and B.BASE <= it.pc <= B.LAST] or [B.BASE])
    last_s = max([it.pc for it in seq0 if it and (ss in it.wr or ss in it.rd) and B.BASE <= it.pc <= B.LAST] or [B.BASE])
    print('%d %s: last write of %s at %03x, last access of %s at %03x' % (a.prog, name, ys, last_y, ss, last_s))

    lo0 = int(a.lo, 16) if a.lo else max(last_y, last_s) - 8
    hi0 = int(a.hi, 16) if a.hi else B.LAST + 1
    widths = [int(x) for x in a.width.split(',')]

    random.seed(5)
    sig = [random.randint(-3000000, 3000000) if i < a.samples // 2 else 0 for i in range(a.samples)]
    ER = [random.randint(-8000, 8000) for _ in range(0x10000)]
    RG = [random.randint(-3000000, 3000000) for _ in range(128)]

    rnd = random.Random(7)
    variants = [{}, {k: max(v) for k, v in ccs.items()}, {k: min(v) for k, v in ccs.items()}]
    variants += [{k: rnd.choice(sorted(v)) for k, v in ccs.items()} for _ in range(2)]
    print('parameter slots %d (%d may switch an accumulator write off), coefficient variants %d' % (
        len(ccs), sum(1 for it in items.values() if it.maybe), len(variants)))

    def with_cc(img, var):
        img = list(img)
        for k, c in var.items():
            img[k] = img[k] & ~0xff | c
        return img

    def run_all(img, oracle):
        return [run(with_cc(img, v), oracle) for v in variants]

    def run(img, oracle):
        L = Lsp(img)
        L.eram, L.ring = list(ER), list(RG)
        out = []
        for x in sig:
            out.append(L.step(x, x // 3))
            if oracle:
                if L.rr(yc + 1) < 0:
                    L.wr(sc + 1, L.rr(sc + 1) + 2)
                if pre and L.rr(pre[0] + 1) < 0:
                    L.wr(pre[1] + 1, L.rr(pre[1] + 1) + 2)
                for y_, s_ in others:
                    if L.rr(y_ + 1) < 0:
                        L.wr(s_ + 1, L.rr(s_ + 1) + 2)
        return out, [L.rr(m) for m in range(128)]

    stock_full = B.full(([0] * (B.LAST + 1))[B.BASE:], fw)
    ref_img = list(full)
    if pre or a.base:   # the oracle reference: stock program (the placed pre correction is replaced by its oracle)
        sp = [0] * (B.LAST + 1)
        sp[B.BASE:B.BASE + len(w)] = w
        ref_img = B.full(sp[B.BASE:], fw)
    ref = run_all(ref_img, True)
    del stock_full

    found = []
    tried = 0
    t0 = time.time()
    for lo in range(lo0, hi0):
        for W in widths:
            hi = min(lo + W, hi0)
            if hi - lo < 8:
                continue
            if any(lo <= p < hi for p in fixed_extra):
                continue
            for T, V in (('A', 'B'), ('B', 'A')):
                res = schedule(full, dig, seq0, items, lo, hi, anchored, fix_items(T, V)[0], order_preds, win,
                               wstart_pos, ys, ss, a.nodes)
                tried += 1
                if res is None:
                    continue
                img, desc = res
                if run_all(img, False) == ref:
                    print('FOUND lo=%03x hi=%03x T=%s V=%s  %s' % (lo, hi, T, V, desc))
                    fx = others + ([(pre[0], pre[1])] if pre else []) + [(yc, sc)]
                    found.append({'lo': min([lo] + [x for x in fixed_extra if x >= B.BASE]),
                                  'hi': max([hi] + [x + 1 for x in fixed_extra if x <= B.LAST]), 'fixes': fx,
                                  'T': T, 'V': V, 'desc': desc,
                                  'program': ['%06x' % x for x in img[B.BASE:B.LAST + 1]]})
                    if len(found) >= a.found:
                        break
                else:
                    print('  schedule at lo=%03x hi=%03x %s%s differs from the oracle in lsp_sim' % (lo, hi, T, V))
                    if os.environ.get('RELAYOUT_DUMPBAD'):
                        json.dump({'lo': lo, 'hi': hi, 'desc': desc, 'program': ['%06x' % x for x in img[B.BASE:B.LAST + 1]]},
                                  open(os.environ['RELAYOUT_DUMPBAD'], 'w'))
            if len(found) >= a.found:
                break
        if len(found) >= a.found:
            break
    print('regions tried %d, found %d, %.0f s' % (tried, len(found), time.time() - t0))
    if a.out and found:
        json.dump(found, open(a.out, 'w'), indent=1)


def place(p, yc_, sc_, T, V, g, f1, f2, J, S, dest):
    """lsp_fixsearch.py's scattered correction (the PRE form)."""
    p = list(p)
    d = lambda pc: p[pc] & DIG
    if g is not None:
        p[g] = d(g) | (0x20 | (0x40 if T == 'B' else 0)) << 16 | ((0x80 | yc_) << 8) | 0x20
    p[f1] = d(f1) | (0x20 | (0x40 if V == 'B' else 0)) << 16 | (0x01 << 8) | 0x02
    p[f2] = d(f2) | ((0x40 if V == 'B' else 0)) << 16 | ((0x80 | sc_) << 8) | 0x20
    p[J] = d(J) | (0xd06e00 if T == 'B' else 0xc86e00) | ((dest + 0x80) // 2)
    p[S] = d(S) | ((0x10 if V == 'B' else 0x08) << 16) | (sc_ << 8)
    return p


def schedule(full, dig, seq0, items, lo, hi, anchored, fix, order_preds, win, wstart_pos, ys, ss, max_nodes):
    """DFS over slots lo..hi-1. Returns (image, description) or None."""
    region = [seq0[pc] for pc in range(lo, hi) if seq0[pc] is not None and not anchored(pc)]
    anchors = {pc: seq0[pc] for pc in range(lo, hi) if anchored(pc)}
    nslots = hi - lo - len(anchors)
    if len(region) + 4 > nslots:          # g f1 f2 J S + the skipped slots: at least 4 more slots than the region's words
        return None
    preds, _ = order_preds(region, seq0)
    rnames = {it.name for it in region} | {it.name for it in anchors.values() if it}
    for it in region:
        preds[it.name] &= rnames           # predecessors outside the region are before lo already
    for pc, it in anchors.items():
        if it is not None:
            preds[it.name] = order_preds([it], seq0)[0][it.name] & {r.name for r in region}
    fixmap = {f.name: f for f in fix}
    # the correction comes after every program access in the region of y (writes) and s (any)
    after_prog = {it.name for it in region + [x for x in anchors.values() if x] if (ys in it.wr) or (ss in it.wr) or (ss in it.rd)}
    preds['g'] = {n for n in after_prog if ys in (items[n].wr)}
    preds['f2'] = {n for n in after_prog if ss in items[n].wr} | {'f1'}
    preds['S'] = set(after_prog) | {'f2'}
    preds['f1'] = set()
    preds['J'] = {'g'}
    # program accesses of y / s after the region would see the correction early (oracle at the end of the pass)
    for pc in range(hi, B.LAST + 1):
        it = seq0[pc]
        if it and ((ys in it.wr) or (ss in it.wr) or (ss in it.rd)):
            return None

    seq = list(seq0)
    for pc in range(lo, hi):
        if not anchored(pc):
            seq[pc] = None
    last = {'A': (None, ()), 'B': (None, ())}
    hist = []                       # producers after each slot (prefix up to lo computed once)
    for pc in range(lo):
        it = seq[pc]
        if it is not None and it.wacc:
            last[it.wacc] = last_after(last[it.wacc], it)
        hist.append(dict(last))
    placed = set()
    nodes = [0]
    jinfo = {}                      # J slot -> (S slot, dest)

    def prod_before(t, acc):        # last writer at or before slot t
        return hist[t][acc] if t >= 0 else (None, ())

    def ok_at(it, t):
        if it.dacc and prod_before(t - 3, it.dacc) != it.dprod:
            return False
        if it.live and prod_before(t - 1, it.live) != it.lprod:
            return False
        if it.prev_mem is not None:
            pw = seq[t - 1].word if seq[t - 1] is not None else dig[t - 1]
            if decode(pw & 0xffffff).mem != it.prev_mem:
                return False
        if t in wstart_pos and dig[t] and is_wstart((it.word & ~DIG) | dig[t]) != is_wstart(full[t]):
            return False
        return True

    def ok_empty(t):
        return not (t in wstart_pos and is_wstart(full[t]))

    remaining = [it.name for it in region] + [f.name for f in fix]
    allitems = dict(items)
    allitems.update(fixmap)

    def push(t, it):
        seq[t] = it
        last = dict(hist[t - 1]) if t else {'A': (None, ()), 'B': (None, ())}
        if it is not None and it.wacc:
            last[it.wacc] = last_after(last[it.wacc], it)
        hist.append(last)

    def pop():
        hist.pop()

    def rec(t, todo, forced):
        nodes[0] += 1
        if nodes[0] > max_nodes:
            return None
        if t == hi:
            if todo:
                return None
            ok, n = True, 0
            for u in range(hi, WORDS):     # every word after the region still sees its producers (a read reaches back
                                           # past any number of words that leave the accumulator alone)
                it = seq[u]
                if it is not None and not ok_at(it, u):
                    ok = False
                    break
                push(u, it)
                n += 1
            for _ in range(n):
                pop()
            return True if ok else None
        free_left = sum(1 for u in range(t, hi) if u not in anchors)
        if len(todo) > free_left:
            return None
        if t in anchors:
            it = anchors[t]
            if t in forced:
                return None
            if it is not None:
                if preds[it.name] - placed:
                    return None
                if not ok_at(it, t):
                    return None
                placed.add(it.name)
            push(t, it)
            r = rec(t + 1, todo, forced)
            pop()
            if it is not None and r is None:
                placed.discard(it.name)
            return r
        if t in forced:                     # S at J+2, the pad (skipped) slot
            want = forced[t]
            if want == 'S':
                it = fixmap['S']
                if (preds['S'] - placed) or not ok_at(it, t) or t in win:
                    return None
                placed.add('S')
                push(t, it)
                r = rec(t + 1, [x for x in todo if x != 'S'], forced)
                pop()
                if r is None:
                    placed.discard('S')
                return r
            if t in win or not ok_empty(t):
                return None
            push(t, None)
            r = rec(t + 1, todo, forced)
            pop()
            return r
        # candidates: stock order first, then the correction, then an empty slot
        cands = [n for n in todo if n not in ('S',)]
        cands.sort(key=lambda n: (allitems[n].pc if allitems[n].pc is not None else 10000 + ['g', 'f1', 'f2', 'J'].index(n)))
        for n in cands:
            it = allitems[n]
            if preds[n] - placed:
                continue
            if not ok_at(it, t):
                continue
            nf = forced
            if n == 'J':
                s_slot = t + 2
                dest = t + 3 if (t + 3) % 2 == 0 else t + 4
                if dest >= hi or dest > 0x17e or s_slot in anchors or (dest - 1) in anchors:
                    continue
                nf = dict(forced)
                nf[s_slot] = 'S'
                if dest == t + 4:
                    nf[t + 3] = 'pad'
                it = Item('J', (it.word & ~0xff) | ((dest + 0x80) // 2))
                for k in ('rd', 'wr', 'dacc', 'dprod', 'wacc', 'live', 'lprod', 'prev_mem'):
                    setattr(it, k, getattr(fixmap['J'], k))
                jinfo['J'] = (t, s_slot, dest)
            placed.add(n)
            push(t, it)
            r = rec(t + 1, [x for x in todo if x != n], nf)
            pop()
            if r is not None:
                return r
            placed.discard(n)
        if ok_empty(t):
            push(t, None)
            r = rec(t + 1, todo, forced)
            pop()
            if r is not None:
                return r
        return None

    sys.setrecursionlimit(10000)
    r = rec(lo, remaining, {})
    if r is None:
        return None
    img = []
    for pc in range(WORDS):
        it = seq[pc]
        if lo <= pc < hi:
            img.append(((it.word & ~DIG) | dig[pc]) if it is not None else dig[pc])
        else:
            img.append(full[pc])
    moved = sum(1 for pc in range(lo, hi) if seq[pc] is not None and seq[pc].pc is not None and seq[pc].pc != pc)
    pos = {seq[pc].name: pc for pc in range(lo, hi) if seq[pc] is not None and seq[pc].pc is None}
    desc = 'g=%03x f1=%03x f2=%03x J=%03x S=%03x dest=%03x, %d stock words moved' % (
        pos['g'], pos['f1'], pos['f2'], jinfo['J'][0], jinfo['J'][1], jinfo['J'][2], moved)
    return img, desc


if __name__ == '__main__':
    main()
