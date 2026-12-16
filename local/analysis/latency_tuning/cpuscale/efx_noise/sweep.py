#!/usr/bin/env python3
"""EFX の種類の切り替え (40 03 00 = 04 02) の前に k 標本の待ちを足して、切り替え以降を少しずつずらして鳴らす (第 117 回)。
--traffic なら、切り替えから 0.25 s の間 1 ms ごとに ch16 の CC#1 を送って SH を忙しくする。描いた音の最大を出す。

    XPTRACE_CPUSCALE=64 local/venv/bin/python local/analysis/latency_tuning/cpuscale/efx_noise/sweep.py K [--traffic] [--smf nonote10.mid]
    例: seq 0 16 319 | xargs -P 10 -I{} sh -c "XPTRACE_CPUSCALE=1 local/venv/bin/python .../sweep.py {}" > sweep0.txt
"""
import argparse
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', '..', '..', 'tools', 'common'))
import xptrace_probe as P  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument('k', type=int)
ap.add_argument('--traffic', action='store_true')
ap.add_argument('--smf', default=os.path.join(HERE, 'nonote10.mid'))
a = ap.parse_args()
lines = []
for l in P.build(a.smf):
    if l.startswith('midi f0 41 10 42 12 40 03 00 04 02'):
        if a.k:
            lines.append(f'wait {a.k}')
        lines.append(l)
        if a.traffic:
            for i in range(250):
                lines += ['wait 32', f'midi bf 01 {i % 128:02x}']
        continue
    lines.append(l)
name = os.path.join(HERE, 'work', f'sw_{os.environ.get("XPTRACE_CPUSCALE", "1")}_{int(a.traffic)}_{a.k}')
P.run(lines, name)
x = np.fromfile(name + '.raw', np.float32)
print(a.k, int(a.traffic), f'{np.abs(x).max():.6f}')
for ext in ('.raw', '.t', '.t1'):
    if os.path.exists(name + ext):
        os.remove(name + ext)
