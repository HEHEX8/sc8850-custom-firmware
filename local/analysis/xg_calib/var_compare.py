#!/usr/bin/env python3
"""var_capture.py の録音から、Variation の種類ごとに MU1000 と 8850 を比べる (第 112 回)。基準は種類 00 00 (NO EFFECT) の録音。

衝撃 (Claves、0 秒): 10 ms ごとのエネルギーから基準を引いた「効果の分」の包絡線 →
  tail_db: 0.03〜1.4 秒の効果の分 / 基準の直接音 (最初の 30 ms)、echo_ms: 効果の分の最初の山 (20 ms 以降)、t20: 効果の分の山から 20 dB 下がるまで
持続音 (Organ C4、1.5〜2.5 秒) の 1.7〜2.4 秒: tone_db: 大きさの変化 (基準との差)、hi_db: 2 kHz より上の割合の変化 (歪みの目安)、
  am_hz / am_db: 5 ms ごとの大きさの揺れの速さと深さ (Tremolo / Auto Pan / Rotary の目安。左右それぞれの揺れの大きい方)

    local/venv/bin/python var_compare.py        → results/var_compare.json と表
"""
import json
import os
import sys
import numpy as np
import dual as D
import measure as M
sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools/custom')
sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools')
import toolpath  # noqa: E402,F401
import sc8850_xgbridge as XB  # noqa: E402

DIR = f'{D.OUT}/var'
SR = M.SR
NAMES = {}


def env10(x):
    n = len(x) // 320
    return (x[:n * 320] ** 2).reshape(n, 320).mean(1)


def stats(a, ref):
    m, r = a.mean(1), ref.mean(1)
    t0, tr = M.onset(m, 0.32), M.onset(r, 0.32)
    seg = lambda x, t, s, e: x[int((t + s) * SR):int((t + e) * SR)]
    ea, er = env10(seg(m, t0, -0.005, 1.45)), env10(seg(r, tr, -0.005, 1.45))
    n = min(len(ea), len(er))
    ex = np.maximum(ea[:n] - er[:n], 0)
    direct = er[:4].sum()
    tail = ex[3:140].sum()
    out = dict(tail_db=float(10 * np.log10(tail / direct + 1e-12)))
    if tail > direct * 1e-4:
        pk = 2 + int(np.argmax(ex[2:140]))
        out['echo_ms'] = pk * 10.0
        after = ex[pk:140]
        below = np.nonzero(after < ex[pk] * 0.01)[0]
        out['t20'] = float(below[0] * 0.01) if len(below) else 1.4
    ta, trf = seg(a, t0, 1.7, 2.4), seg(ref, tr, 1.7, 2.4)
    p = lambda x: float(np.mean(x ** 2) + 1e-20)
    out['tone_db'] = float(10 * np.log10(p(ta) / p(trf)))
    hi = lambda x: p(M.bandpass(x.mean(1), 2000, 15000)) / p(x.mean(1))
    out['hi_db'] = float(10 * np.log10(hi(ta) / hi(trf)))
    best = (0.0, 0.0)
    for ch in (0, 1):
        y = ta[:, ch]
        k = len(y) // 160
        e = 10 * np.log10(np.mean(y[:k * 160].reshape(k, 160) ** 2, 1) + 1e-20)
        e = e - e.mean()
        F = np.abs(np.fft.rfft(e * np.hanning(k), 4096))
        f = np.fft.rfftfreq(4096, 0.005)
        sel = (f > 0.5) & (f < 20)
        if e.std() > best[1]:
            best = (float(f[sel][np.argmax(F[sel])]), float(e.std()))
    out['am_hz'], out['am_db'] = best
    return out


if __name__ == '__main__':
    xg = {(m, l): (t, p) for m, l, t, p in XB.XGFX}
    out = {}
    refs = {dev: np.load(f'{DIR}/{dev}_0000.npy') for dev in ('mu', 'sc') if os.path.exists(f'{DIR}/{dev}_0000.npy')}
    for (msb, lsb) in sorted(xg):
        if (msb, lsb) == (0, 0):
            continue
        key = f'{msb:02x}{lsb:02x}'
        row = {}
        for dev, ref in refs.items():
            path = f'{DIR}/{dev}_{key}.npy'
            if os.path.exists(path):
                row[dev] = stats(np.load(path).astype(float), ref.astype(float))
        if row:
            out[key] = row
    json.dump(out, open('results/var_compare.json', 'w'), indent=1)
    f = lambda d, k, fmt: (fmt % d[k]) if d and k in d else '-'
    print('種類   尾 dB (MU/SC)    こだま ms     t20 s       持続 dB       倍音 dB       揺れ Hz / dB')
    for key, row in out.items():
        m, s = row.get('mu'), row.get('sc')
        print(f"{key}  {f(m,'tail_db','%+5.1f')}/{f(s,'tail_db','%+5.1f')}  {f(m,'echo_ms','%4.0f')}/{f(s,'echo_ms','%4.0f')}  "
              f"{f(m,'t20','%4.2f')}/{f(s,'t20','%4.2f')}  {f(m,'tone_db','%+5.1f')}/{f(s,'tone_db','%+5.1f')}  "
              f"{f(m,'hi_db','%+5.1f')}/{f(s,'hi_db','%+5.1f')}  {f(m,'am_hz','%4.1f')}/{f(s,'am_hz','%4.1f')} {f(m,'am_db','%3.1f')}/{f(s,'am_db','%3.1f')}")
