#!/usr/bin/env python3
"""曲を流したときの SERV の巡回の間隔を、区間ごとに並べる (エミュ、2026-12-19)。

    local/venv/bin/python local/analysis/heavy_demo/servtl.py 曲.mid [像.bin ...]   (像を省くと純正)

SERV は 1 巡ごとに 0x21f67a で RAM 0x1004cf8 に書く (servrate_n.py と同じ目印)。止まっている間はエンベロープ・LFO・ベンドが進まない。
"""
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[3]
for p in ('tools', 'tools/firmware', 'tools/common'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import smf_to_xptrace as S  # noqa: E402
import xp_probe as X  # noqa: E402
import sc8850_bench as B  # noqa: E402


def serv_times(mid, image=None):
    lines = ['writes 0'] + S.script(mid).lines[1:]
    roms = B.emu_roms(image) if image else X.ROMS
    r = subprocess.run([X.DRIVER, roms, X.WAVE, os.devnull], input='\n'.join(lines) + '\n', text=True, capture_output=True,
                       env=dict(os.environ, XPTRACE_WRITEPC='1004cf8 1004cfa'))
    t = np.array([int(f[1]) for f in (x.split() for x in r.stderr.splitlines() if x.startswith('W ')) if f[5] == '21f67a']) / 32.0
    return t / 1000.0 - 10.0          # 秒 (起動の 10 秒を引く)


if __name__ == '__main__':
    mid = sys.argv[1]
    imgs = sys.argv[2:] or [None]
    res = {im: serv_times(mid, im) for im in imgs}
    names = {im: (Path(im).stem.split('_')[-1] if im else '純正') for im in imgs}
    end = max(t[-1] for t in res.values())
    print('秒       ' + ''.join(f'{names[im]:>24s}' for im in imgs))
    for a in np.arange(0, end, 3.0):
        row = f'{a:4.0f}-{a + 3:<4.0f}'
        for im in imgs:
            t = res[im]
            d = np.diff(t[(t >= a) & (t < a + 3)])
            row += f'   中央 {np.median(d) * 1000 if len(d) else float("nan"):6.1f} 最大 {d.max() * 1000 if len(d) else 3000:7.1f}'
        print(row)
