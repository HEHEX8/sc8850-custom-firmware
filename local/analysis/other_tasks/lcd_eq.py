#!/usr/bin/env python3
"""2 つの像で曲を流し、決まった時点ごとに液晶の絵 (PBM) を取り、同じかを比べる (2026-12-19、Build 0167)。

    local/venv/bin/python local/analysis/other_tasks/lcd_eq.py SONG.mid A.bin B.bin 秒,秒,...
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in ('tools', 'tools/common', 'tools/firmware'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_bench as B  # noqa: E402

smf, imgs, times = sys.argv[1], sys.argv[2:4], [float(x) for x in sys.argv[4].split(',')]


def run(image):
    d = tempfile.mkdtemp()
    pend = [(int(t * 32000), f'lcd {d}/t{k}.pbm') for k, t in enumerate(times)]
    out, t = [], 0
    for l in S.script(smf, tail=0.5).lines[1:]:
        if l.startswith('wait '):
            n = int(l.split()[1])
            while pend and t < pend[0][0] <= t + n:
                m, c = pend.pop(0)
                out += [f'wait {m - t}', c]
                n -= m - t
                t = m
            out.append(f'wait {n}')
            t += n
        else:
            out.append(l)
        if not pend:
            break
    subprocess.run([X.DRIVER, B.emu_roms(image), X.WAVE, os.devnull], input='\n'.join(['writes 0'] + out) + '\n', text=True, capture_output=True)
    return [open(f'{d}/t{k}.pbm', 'rb').read() if os.path.exists(f'{d}/t{k}.pbm') else b'' for k in range(len(times))]


a, b = run(imgs[0]), run(imgs[1])
for t, x, y in zip(times, a, b):
    nx = x.count(b'1') if x else -1
    print(f'{t:6.1f} 秒: 同じ {x == y}  黒い点 A {nx} / B {y.count(b"1") if y else -1}')
