#!/usr/bin/env python3
"""EFX (LSP) のプログラムの一続きを並べ直し、DC ブロッカーの補正をその中に収める (docs/LSP再配置ビルド検討.md、段階 1)。

補正は lsp_fixsearch.py が散らばった空き語に置くものと同じ: 周の終わりに "if R[y] < 0 then R[s] += 2"
(手本 / oracle)。ここではそれを 1 つの続いたかたまりにし、ある区間のプログラム自身の命令と一緒に並べる:

    g  T = R[y]           f1 V = 2           f2 V += R[s]
    J  jmp.nonneg T -> D  (J+1: 遅延スロット / delay slot、どの語でもよい)   J+2: R[s] <- V (跳んだときは飛ばされる)   [詰め物]   D (偶数)

並べ手 (scheduler) は区間の枠を左から右へ埋める。動かさないもの: ファームのパラメーターの枠、ERAM の転送、
音の入出力、跳び、区間の外のすべての語。ビット 16-18 (ERAM のアドレスの桁) は位置に付いた層: どの
枠も、そこへどの語が来ても自分の桁を保つ。置く語ごとに守る決まり (解釈は lsp_sim から):
  - リングの升、c1 / c2 / tap: 片方が書く 2 つのアクセスの組はすべて元の順を保つ。
  - 累算器: 源の読み (A / B / 生の A) は枠 t-3 のあとの累算器を見、累算は t-1 のあとを見る。
    どちらも純正のプログラムと同じ、値を作った語を見なければならない。
  - imm50: 前の語が同じメモリーの欄を持つこと。書きの始まりの検出 (ERAM の書きの pc-8 / pc-9) を保つ。
  - 飛ばされる語 (蓄え、詰め物) は ERAM のどの窓の外にも置く (実機は実行した順で窓を取る)。
見つけた並びはどれも lsp_sim で判定する: 純正 + 理想の補正 (oracle) == 並べ直した像、入力・リング・ERAM はでたらめ。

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
    """ERAM の転送 (lsp_sim は像を丸ごと読んだときだけ印を付ける): 読みの枠か、源を持つ書きの保持 (latch)"""
    o = decode(w & 0xffffff)
    return o.op == 'sp' and o.src is not None and (S_RD0 <= o.slot <= S_RD0 + 3 or o.slot == S_WLATCH)


def effects(w, prev_mem):
    """1 語の (読むもの, 書くもの, 遅れて読む累算器, じかに読む累算器, 書く累算器)。資源は文字列。"""
    o = decode(w & 0xffffff)
    rd, wr = set(), set()
    if o.op is None:
        return rd, wr, None, None, None
    dacc = {'A': 'A', 'R': 'A', 'B': 'B'}.get(o.src)
    if o.op == 'sp' and (S_RD0 <= o.slot <= S_RD0 + 3 or o.slot == S_IN or (o.slot == S_TAP and o.src != 'R')):
        dacc = None                 # 源は ERAM・音の語に置き換わる (S_TAP は生の A だけを使う)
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
            rd |= {'eram', 'tap'}           # (tap のずれは tap の読みでだけ効くが、どの転送でも保つ)
            wr.add('eram')
    return rd, wr, dacc, live, wacc


class Item:
    def __init__(self, name, word, pc=None):
        self.name, self.word, self.pc = name, word, pc     # pc: 純正での枠 (補正の語なら None)
        self.rd = self.wr = set()
        self.dacc = self.live = self.wacc = None
        self.dprod = self.lprod = None                    # 要る値の作り手 (項目の名前。None = その周にはない)
        self.prev_mem = None                              # imm50: 前の語に要るメモリーの欄
        self.preds = set()
        self.maybe = False                                # 係数が 0 になりうるパラメーターの枠 (そのときは書かない)


def last_after(state, it):
    """累算器の作り手の状態: (確かに書く最後の語, そのあとで書くかもしれない語)"""
    d, ms = state
    return (d, ms + (it.name,)) if it.maybe else (it.name, ())


def param_ccs(n):
    """ファームがプログラム n へ書く {枠: 係数のバイトの集合} (local/analysis/lsp_params.json)"""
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
    """配置 seq (枠 0..WORDS-1 ごとの項目 または None の並び) で、t まで (t を含む) の各累算器の最後の書き手の名前。"""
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
    ap.add_argument('--fix', required=True, help='y,s (周の間のリングの升、16 進。lsp_fixsearch と同じ)')
    ap.add_argument('--pre', help='置いた補正 "y,s,T,V,g,f1,f2,J,S,dest" (lsp_fixsearch の PRE)')
    ap.add_argument('--from', dest='lo', default=None)
    ap.add_argument('--to', dest='hi', default=None)
    ap.add_argument('--width', default='24,32,40')
    ap.add_argument('--nodes', type=int, default=50000)
    ap.add_argument('--found', type=int, default=3)
    ap.add_argument('--samples', type=int, default=1800)
    ap.add_argument('--out')
    ap.add_argument('--base', help='前の走りの結果 (--out): その像から始め、その区間は動かさない')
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
        fixed_extra |= set(range(pre[7], pre[9]))            # J .. dest: 跳び、その遅延スロット、飛ばされる語
    others = []                                               # 像に既にある補正 (oracle の組)
    if a.base:
        r = json.load(open(a.base))[0]
        prog = [0] * B.BASE + [int(x, 16) for x in r['program']]
        fixed_extra |= set(range(r['lo'], r['hi']))
        others = [tuple(x) for x in r.get('fixes', [])]
    full = B.full(prog[B.BASE:], fw)                         # 384 語: 頭 0-9、プログラム、枠組み 0x170-
    dig = [x & DIG for x in full]

    # ERAM の転送の窓 (静的: これらのプログラムではどの窓の中にも跳びはない)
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

    # 純正の項目と、それに要る作り手・順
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
        """区間の項目ごとに、その前に来なければならない項目 (どこにあってもよい) の名前。"""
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

    # 補正の項目 (T, V)
    def fix_items(T, V):
        ys, ss = 'r%02x' % yc, 'r%02x' % sc
        g = Item('g', (0x20 | (0x40 if T == 'B' else 0)) << 16 | (0x80 | yc) << 8 | 0x20)
        f1 = Item('f1', (0x20 | (0x40 if V == 'B' else 0)) << 16 | 0x0102)
        f2 = Item('f2', (0x40 if V == 'B' else 0) << 16 | (0x80 | sc) << 8 | 0x20)
        J = Item('J', 0xd06e00 if T == 'B' else 0xc86e00)              # 跳び先のバイトは置いたときに埋める
        S = Item('S', (0x10 if V == 'B' else 0x08) << 16 | sc << 8)
        g.rd, g.wr, g.wacc = {ys}, set(), T
        f1.rd, f1.wr, f1.wacc = set(), set(), V
        f2.rd, f2.wr, f2.live, f2.wacc, f2.lprod = {ss}, set(), V, V, ('f1', ())
        J.rd, J.wr, J.dacc, J.dprod, J.wacc = set(), {'pred'}, T, ('g', ()), 'A'
        S.rd, S.wr, S.dacc, S.dprod = set(), {ss}, V, ('f2', ())
        return [g, f1, f2, J, S], ys, ss

    # プログラムの y (書き) / s (すべて) へのアクセスは補正より前でなければならない: 区間はそれらのあとから始める
    ys, ss = 'r%02x' % yc, 'r%02x' % sc
    last_y = max([it.pc for it in seq0 if it and ys in it.wr and B.BASE <= it.pc <= B.LAST] or [B.BASE])
    last_s = max([it.pc for it in seq0 if it and (ss in it.wr or ss in it.rd) and B.BASE <= it.pc <= B.LAST] or [B.BASE])
    print('%d %s: %s の最後の書き %03x、%s の最後のアクセス %03x' % (a.prog, name, ys, last_y, ss, last_s))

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
    print('パラメーターの枠 %d (累算器の書きを止めうるもの %d)、係数の組 %d' % (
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
    if pre or a.base:   # 手本 (oracle) の基準: 純正のプログラム (置いた pre の補正は、その oracle に置き換える)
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
                    print('  lo=%03x hi=%03x %s%s の並びは lsp_sim で oracle と違う' % (lo, hi, T, V))
                    if os.environ.get('RELAYOUT_DUMPBAD'):
                        json.dump({'lo': lo, 'hi': hi, 'desc': desc, 'program': ['%06x' % x for x in img[B.BASE:B.LAST + 1]]},
                                  open(os.environ['RELAYOUT_DUMPBAD'], 'w'))
            if len(found) >= a.found:
                break
        if len(found) >= a.found:
            break
    print('試した区間 %d、見つけた数 %d、%.0f 秒' % (tried, len(found), time.time() - t0))
    if a.out and found:
        json.dump(found, open(a.out, 'w'), indent=1)


def place(p, yc_, sc_, T, V, g, f1, f2, J, S, dest):
    """lsp_fixsearch.py の散らばった補正 (PRE の形)。"""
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
    """枠 lo..hi-1 を深さ優先で探す (DFS)。(像, 説明) か None を返す。"""
    region = [seq0[pc] for pc in range(lo, hi) if seq0[pc] is not None and not anchored(pc)]
    anchors = {pc: seq0[pc] for pc in range(lo, hi) if anchored(pc)}
    nslots = hi - lo - len(anchors)
    if len(region) + 4 > nslots:          # g f1 f2 J S + 飛ばされる枠: 区間の語より少なくとも 4 枠多く要る
        return None
    preds, _ = order_preds(region, seq0)
    rnames = {it.name for it in region} | {it.name for it in anchors.values() if it}
    for it in region:
        preds[it.name] &= rnames           # 区間の外の先行するものは、もう lo より前にある
    for pc, it in anchors.items():
        if it is not None:
            preds[it.name] = order_preds([it], seq0)[0][it.name] & {r.name for r in region}
    fixmap = {f.name: f for f in fix}
    # 補正は、区間の中のプログラムの y (書き) と s (すべて) へのアクセスのすべてより後に来る
    after_prog = {it.name for it in region + [x for x in anchors.values() if x] if (ys in it.wr) or (ss in it.wr) or (ss in it.rd)}
    preds['g'] = {n for n in after_prog if ys in (items[n].wr)}
    preds['f2'] = {n for n in after_prog if ss in items[n].wr} | {'f1'}
    preds['S'] = set(after_prog) | {'f2'}
    preds['f1'] = set()
    preds['J'] = {'g'}
    # 区間より後のプログラムの y / s へのアクセスは、補正を早く見てしまう (oracle は周の終わり)
    for pc in range(hi, B.LAST + 1):
        it = seq0[pc]
        if it and ((ys in it.wr) or (ss in it.wr) or (ss in it.rd)):
            return None

    seq = list(seq0)
    for pc in range(lo, hi):
        if not anchored(pc):
            seq[pc] = None
    last = {'A': (None, ()), 'B': (None, ())}
    hist = []                       # 各枠のあとの作り手 (lo までの前置きは 1 回だけ計算)
    for pc in range(lo):
        it = seq[pc]
        if it is not None and it.wacc:
            last[it.wacc] = last_after(last[it.wacc], it)
        hist.append(dict(last))
    placed = set()
    nodes = [0]
    jinfo = {}                      # J の枠 -> (S の枠, 跳び先)

    def prod_before(t, acc):        # 枠 t まで (t を含む) の最後の書き手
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
            for u in range(hi, WORDS):     # 区間より後の語も、まだ自分の作り手を見る (読みは、累算器に触らない
                                           # 語をいくつでも越えてさかのぼる)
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
        if t in forced:                     # J+2 の S、詰め物 (飛ばされる) の枠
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
        # 候補: まず純正の順、次に補正、次に空きの枠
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
