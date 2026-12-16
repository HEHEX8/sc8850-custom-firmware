#!/usr/bin/env python3
"""千本桜の ch6〜9 だけ: MU1000 (実機の録音) と各状態を、帯域の形と波高率で比べる (第 110 回)。

    local/venv/bin/python local/analysis/xg_senbon/compare_solo.py 名前...      (名前_ch6_7_8_9.wav、基準は mu1000_ch6_7_8_9.wav)
"""
import os
import sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compare import EDGES, rd, spec  # noqa: E402

fr = np.fft.rfftfreq(8192, 1 / 32000)


def crest(x):
    r = []
    for i in range(0, len(x) - 3200, 3200):
        y = x[i:i + 3200]
        rm = np.sqrt(np.mean(y ** 2))
        if rm > 0.003:
            r.append(np.abs(y).max() / rm)
    return np.median(r)


ref = rd('mu1000_ch6_7_8_9')
pr = spec(ref / np.sqrt(np.mean(ref ** 2)))
print(f'MU1000 波高率 {crest(ref):.2f}')
for n in sys.argv[1:]:
    x = rd(n + '_ch6_7_8_9')
    p = spec(x / np.sqrt(np.mean(x ** 2)))
    print(f'{n:12s} 波高率 {crest(x):.2f}  ', '  '.join(f'{lo}-{hi} {10 * np.log10(p[(fr >= lo) & (fr < hi)].sum() / pr[(fr >= lo) & (fr < hi)].sum()):+5.1f}'
                                              for lo, hi in zip(EDGES, EDGES[1:])))
