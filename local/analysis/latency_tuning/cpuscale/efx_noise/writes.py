#!/usr/bin/env python3
"""XPTRACE_WRITEPC で記録した SH の書き込み ('W now 番地 幅 値 pc pr' の .err) を、標本の位置 (now − 320000) ごとに数える (第 117 回)。
    local/venv/bin/python .../writes.py FILE.err [LO HI [BIN]]      (LSP: 番地 5c0000〜、XP0: a80000〜、XP1: a00000〜)"""
import collections
import sys
OFF = 320000
f = sys.argv[1]
lo, hi = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (0, 1 << 40)
bin_ = int(sys.argv[4]) if len(sys.argv) > 4 else 250
c, pcs = collections.Counter(), collections.Counter()
for l in open(f):
    if not l.startswith('W '):
        continue
    p = l.split()
    t = int(p[1]) - OFF
    if lo <= t < hi:
        c[t // bin_ * bin_] += 1
        pcs[p[5]] += 1
print('標本の位置ごとの件数:', dict(sorted(c.items())))
print('多い PC:', pcs.most_common(8))
