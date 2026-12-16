#!/usr/bin/env python3
"""実機とエミュを標本の単位でそろえて引き算し、区間ごとの差 (信号との比、dB) と、離鍵のあとの包絡の比を出す (第 117 回)。
    local/venv/bin/python local/analysis/calib_tva/diffwave.py stim.mid.json work/emu.npy work/hw1.npy"""
import json, sys
import numpy as np
sys.path.insert(0, __file__.rsplit('/', 1)[0])
SR = 32000
stim = json.load(open(sys.argv[1]))['notes']
import compare as C   # onsets を借りる (compare.py は引数なしで読み込むと何もしない)
e = np.load(sys.argv[2]).astype(np.float64); h = np.load(sys.argv[3]).astype(np.float64)
oe, oh = C.onsets(e), C.onsets(h)
def rms(x): return np.sqrt((x ** 2).mean()) + 1e-20
for k, n in enumerate(stim):
    # ±40 標本で相互相関の最大にそろえる
    a0, b0 = oe[k], oh[k]
    ref = e[a0:a0 + 4000, 0]
    best = max(range(-40, 41), key=lambda d: np.dot(ref, h[b0 + d:b0 + d + 4000, 0]))
    b0 += best
    L = int(2.2 * SR)
    ee, hh = e[a0:a0 + L], h[b0:b0 + L]
    segs = [('頭 0-20', 0, 20), ('頭 20-200', 20, 200), ('保持 .3-.9 s', 9600, 28800), ('離鍵 0-50 ms', 32000, 33600),
            ('離鍵 50-200 ms', 33600, 38400), ('離鍵 200-600 ms', 38400, 51200)]
    out = []
    for name, a, b in segs:
        d = rms(hh[a:b] - ee[a:b]) / rms(hh[a:b]); g = rms(hh[a:b]) / rms(ee[a:b])
        out.append(f'{name}: 差 {20 * np.log10(d):6.1f} dB 比 {g:5.3f}')
    print(f"== {n['tone']} vel {n['vel']} (ずれ {best})\n   " + '\n   '.join(out))
