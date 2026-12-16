#!/usr/bin/env python3
"""パン (CC10) の効き方を MU1000 と 8850 で測る (第 112 回)。Saw Lead の C4 を CC10 = 0〜127 の 9 段で、左右それぞれの大きさ (dB)。

    local/venv/bin/python pan_curve.py      → results/pan_curve.json
"""
import json
import numpy as np
import dual as D

PANS = (0, 1, 16, 32, 48, 64, 80, 96, 112, 127)

if __name__ == '__main__':
    ev = [(-1.0, bytes.fromhex('c0 51')), (-0.98, bytes.fromhex('b0 5b 00')), (-0.96, bytes.fromhex('b0 5d 00')), (-0.94, bytes.fromhex('b0 5e 00'))]
    for k, p in enumerate(PANS):
        t = k * 0.8
        ev += [(t, bytes([0xb0, 10, p])), (t + 0.1, bytes.fromhex('90 3c 64')), (t + 0.6, bytes.fromhex('80 3c 00')), (t + 0.605, bytes.fromhex('b0 78 00'))]
    r = D.run('pan_curve', ev, len(PANS) * 0.8 + 0.5, setup_wait=2.0)
    out = {}
    for dev, a in r.items():
        rows = []
        for k, p in enumerate(PANS):
            s = int((0.42 + k * 0.8 + 0.2) * 32000)
            y = a[s:s + int(0.35 * 32000)]
            rows.append([float(10 * np.log10(np.mean(y[:, c] ** 2) + 1e-20)) for c in (0, 1)])
        out[dev] = rows
    json.dump(out, open('results/pan_curve.json', 'w'), indent=1)
    for dev in out:
        c = out[dev][PANS.index(64)]
        print(dev, ' '.join(f'{p}:{l - c[0]:+.1f}/{r - c[1]:+.1f}' for p, (l, r) in zip(PANS, out[dev])))
