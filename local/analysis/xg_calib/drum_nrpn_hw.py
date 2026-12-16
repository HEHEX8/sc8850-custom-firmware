#!/usr/bin/env python3
"""XG のドラムの鍵ごとの NRPN (14 Cutoff / 15 Resonance) の効き方を MU1000 と 8850 で比べる (第 112 回、DANCE のドラムが 0136 から 7 dB 大きくなった件)。
試しごとに XG On、ch10 を XG のキット (PC 24 = DANCE と同じ) にし、鍵ごとに NRPN を送ってから 1 打。大きさ (打ってから 0.4 秒) と帯域を、NRPN なしと比べる。

    local/venv/bin/python drum_nrpn_hw.py      → results/drum_nrpn_hw.json
"""
import json
import numpy as np
import dual as D

SLOT, SR = 2.0, 32000
KIT = 24
# (名前, 鍵, [(MSB, 値)])。DANCE の組み合わせと、片方だけ
CASES = []
for key, cut, res in ((35, 33, 70), (65, 35, 100), (42, 120, 50), (38, 62, 84), (36, 40, 100)):
    CASES += [(f'{key} なし', key, []), (f'{key} C{cut}', key, [(0x14, cut)]), (f'{key} R{res}', key, [(0x15, res)]), (f'{key} C{cut} R{res}', key, [(0x14, cut), (0x15, res)])]


def events():
    ev = []
    for k, (_, key, ns) in enumerate(CASES):
        t = k * SLOT
        ev += [(t, D.XG_ON), (t + 0.5, bytes.fromhex('b9 5b 00')), (t + 0.51, bytes.fromhex('b9 5d 00')), (t + 0.52, bytes.fromhex('b9 5e 00')),
               (t + 0.53, bytes.fromhex('b9 00 7f')), (t + 0.54, bytes([0xb9, 0x20, 0])), (t + 0.55, bytes([0xc9, KIT]))]
        for j, (msb, v) in enumerate(ns):
            ev += [(t + 0.65 + 0.03 * j, bytes([0xb9, 0x63, msb])), (t + 0.66 + 0.03 * j, bytes([0xb9, 0x62, key])), (t + 0.67 + 0.03 * j, bytes([0xb9, 0x06, v]))]
        ev += [(t + 0.9, bytes([0x99, key, 100])), (t + 1.0, bytes([0x89, key, 0]))]
    return ev


def bands(x):
    sp = np.abs(np.fft.rfft(x.mean(1) * np.hanning(len(x)))) ** 2
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return [float(10 * np.log10(np.sum(sp[(f >= lo) & (f < lo * 2)]) + 1e-20)) for lo in (44, 88, 177, 355, 710, 1420, 2840, 5680)]


def stats(a, t):
    s0 = int((0.2 + t + 0.9) * SR)
    w = np.convolve(np.sum(a[s0:s0 + SR] ** 2, 1), np.ones(32) / 32, 'same')
    on = s0 + int(np.argmax(w > w.max() * 1e-3))
    y = a[on:on + int(0.4 * SR)]
    return dict(level=float(10 * np.log10(np.mean(np.sum(y ** 2, 1)) + 1e-20)), bands=bands(y))


if __name__ == '__main__':
    r = D.run('drumnrpn', events(), len(CASES) * SLOT + 0.5, setup_wait=1.5)
    out = {n: {d: stats(r[d], k * SLOT) for d in r} for k, (n, _, _) in enumerate(CASES)}
    json.dump(out, open('results/drum_nrpn_hw.json', 'w'), indent=1, ensure_ascii=False)
    print('試し            大きさ (なしとの差) MU / 8850     帯域の差 (63 125 250 500 1k 2k 4k 8k) MU | 8850')
    for n, key, _ in CASES:
        b = out[f'{key} なし']
        o = out[n]
        print(f'{n:14s} {o["mu"]["level"] - b["mu"]["level"]:+6.1f} {o["sc"]["level"] - b["sc"]["level"]:+6.1f}   ',
              ' '.join(f'{x - y:+5.1f}' for x, y in zip(o['mu']['bands'], b['mu']['bands'])), '|',
              ' '.join(f'{x - y:+5.1f}' for x, y in zip(o['sc']['bands'], b['sc']['bands'])))
