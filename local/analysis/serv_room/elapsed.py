#!/usr/bin/env python3
"""SERV の 1 巡ごとに 0x21f67a が 0x1004cf8 へ書く「経過した刻みの数」と、1 巡の間隔を並べる。

    SC8850_ROMS=<組> local/venv/bin/python local/analysis/serv_room/elapsed.py SONG.mid T0 T1 [PATCH.txt]
"""
import collections
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for p in ('tools', 'tools/common', 'tools/firmware'):
    sys.path.insert(0, str(HERE.parents[2] / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402

smf, t0, t1 = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
prefix = [l for l in open(sys.argv[4]).read().splitlines() if l.strip()] if len(sys.argv) > 4 else []
out, t, lim = [], 0, int(t1 * 32000)
for l in S.script(smf, tail=0).lines[1:]:
    if l.startswith('wait '):
        n = min(int(l.split()[1]), lim - t)
        if n <= 0:
            break
        out.append(f'wait {n}')
        t += n
    else:
        out.append(l)
r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'], input='\n'.join(prefix + ['writes 0'] + out) + '\n', text=True,
                   capture_output=True, env=dict(os.environ, XPTRACE_WRITEPC='1004cf8 1004cfa'))
ev = [(int(f[1]), int(f[4], 16)) for f in (x.split() for x in r.stderr.splitlines() if x.startswith('W ')) if f[5] == '21f67a']
boot = 10 * 32000
ev = [(s, v) for s, v in ev if s >= boot + t0 * 32000]
ts = np.array([s for s, _ in ev]) / 32.0
vs = np.array([v for _, v in ev])
d = np.diff(ts)
print(f'{t0}-{t1} 秒: 1 巡 {len(ev)} 回、間隔 中央 {np.median(d):.1f} ms、経過の刻み 中央 {np.median(vs):.0f}、平均 {vs.mean():.2f}')
print('経過の刻みの分布:', sorted(collections.Counter(vs.tolist()).items())[:20])
if os.environ.get('PERSEC'):    # 10 秒ごとの間隔の中央と経過の刻みの平均
    for a in range(int(t0), int(t1), 10):
        m = (ts >= (boot / 32 + a * 1000)) & (ts < (boot / 32 + (a + 10) * 1000))
        if m.sum() > 2:
            print(f'  {a:4d}-{a + 10:4d} 秒: 1 巡 {m.sum():5d} 回、間隔 中央 {np.median(np.diff(ts[m])):5.1f} ms、経過の刻み 平均 {vs[m].mean():.2f}')
