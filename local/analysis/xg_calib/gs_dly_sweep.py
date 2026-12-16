#!/usr/bin/env python3
"""8850 だけ、GS モード: システムの Delay の Time Center (40 01 52) と Time Ratio Left / Right (53 / 54) → こだまの時刻 (第 112 回)。
刺激: ch10 の Claves (Delay の送りは CC94 = 127 と NRPN 1F)、Reverb / Chorus の送り 0。Level / 中央・左右の大きさは 127、Feedback 0。
こだまの時刻は 10 ms ごとのエネルギーの山 (左右別)。results/gs_dly_sweep.json

    local/venv/bin/python gs_dly_sweep.py
"""
import json
import numpy as np
import dual as D
import measure as M
import var_compare as C

SR = M.SR


def setup(center, rl, rr):
    s = [D.gs((0x40, 0x01, 0x50), 0)]
    for lo, v in ((0x51, 0), (0x52, center), (0x53, rl), (0x54, rr), (0x55, 127), (0x56, 127), (0x57, 127), (0x58, 127), (0x59, 64), (0x5a, 0)):
        s.append(D.gs((0x40, 0x01, lo), v))
    s += [bytes.fromhex('b9 5b 00'), bytes.fromhex('b9 5d 00'), bytes.fromhex('b9 5e 7f'), bytes.fromhex('b9 07 7f')]
    for msb, v in ((0x1d, 0), (0x1e, 0), (0x1f, 0x7f)):
        s += [bytes([0xb9, 0x63, msb]), bytes([0xb9, 0x62, 0x4b]), bytes([0xb9, 0x06, v])]
    return s


def first_peak(x):
    t0 = M.onset(x.mean(1), 0.32)
    out = []
    for ch in (0, 1):
        e = C.env10(x[int(t0 * SR):int((t0 + 2.4) * SR), ch])
        d = e[:3].sum()
        k = [i for i in range(4, len(e) - 1) if e[i] > e[i - 1] and e[i] >= e[i + 1] and e[i] > d * 0.01]
        out.append(k[0] * 10 if k else None)
    return out


if __name__ == '__main__':
    out = {}
    plan = [(c, 24, 24) for c in (1, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 105, 110, 115)] + [(80, r, 24) for r in (1, 12, 36, 60, 96, 120)]
    for c, rl, rr in plan:
        ev = [(-1.6 + 0.02 * k, m) for k, m in enumerate(setup(c, rl, rr))] + [(0.0, bytes.fromhex('99 4b 7f')), (0.05, bytes.fromhex('89 4b 00'))]
        r = D.run(f'gsdly_{c}_{rl}_{rr}', ev, 2.5, setup_wait=2.5, devs=('sc',), reset=D.GS_RESET)['sc']
        L, R = first_peak(r)
        out[f'{c} {rl} {rr}'] = dict(left_ms=L, right_ms=R)
        print(c, rl, rr, L, R, flush=True)
        json.dump(out, open('results/gs_dly_sweep.json', 'w'), indent=1)
