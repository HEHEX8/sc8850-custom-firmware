#!/usr/bin/env python3
"""負荷の音を減らした SC8850_SERV_RATE (負荷の区間 6〜12 秒に Strings を N パート x 8 音、音量 0)。
SERV の 1 巡が 10 ms 前後になる中くらいの負荷で、1 巡の短縮が段の間隔に出るかを見る (第 118 回)。

    local/venv/bin/python local/analysis/serv_room/servrate_n.py make N 出力.mid
    local/venv/bin/python local/analysis/serv_room/servrate_n.py emu N 0158の組 0159の組   (エミュの 1 巡の間隔を負荷の区間で)
"""
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
for p in ('tools', 'tools/hwtest', 'tools/firmware', 'tools/common'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import sc8850_hwtest_servrate as R  # noqa: E402


def make(n, path):
    orig = R.events

    def ev():
        out = []
        for t, m in orig():
            if m and (m[0] & 0xf0) in (0x80, 0x90) and (m[0] & 0x0f) != 0:
                c = m[0] & 0x0f
                if [x for x in range(1, 16) if x != 9].index(c) >= n:
                    continue
            out.append((t, m))
        return out
    R.events = ev
    R.make(path)
    R.events = orig


if __name__ == '__main__':
    if sys.argv[1] == 'make':
        make(int(sys.argv[2]), sys.argv[3])
    else:
        import smf_to_xptrace as S
        import xp_probe as X
        n = int(sys.argv[2])
        mid = str(ROOT / f'local/analysis/serv_room/work/servrate_{n}.mid')
        make(n, mid)
        lines = ['writes 0'] + S.script(mid, tail=0).lines[1:]
        for roms in sys.argv[3:]:
            r = subprocess.run([X.DRIVER, roms, X.WAVE, os.devnull], input='\n'.join(lines) + '\n', text=True, capture_output=True,
                               env=dict(os.environ, XPTRACE_WRITEPC='1004cf8 1004cfa'))
            t = np.array([int(f[1]) for f in (x.split() for x in r.stderr.splitlines() if x.startswith('W ')) if f[5] == '21f67a']) / 32.0
            t = t - 10000
            m = (t > 7000) & (t < 12000)
            d = np.diff(t[m])
            print(f'N={n} {Path(roms).name}: 負荷の区間の 1 巡 中央 {np.median(d):.2f} ms、平均 {d.mean():.2f} ms、90 % {np.percentile(d, 90):.1f}')
