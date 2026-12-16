#!/usr/bin/env python3
"""stim_chord の録音から、N ごとに (左の頭 − 右の頭 − 32000) の平均を出す (第 117 回)。
    local/venv/bin/python local/analysis/calib_tva/meas_chord.py stim_chord.mid.json work/A.npy ..."""
import json, sys
import numpy as np
SR = 32000
tr = json.load(open(sys.argv[1]))['trials']
rows = {}
for f in sys.argv[2:]:
    x = np.load(f).astype(np.float64); L, R = x[:, 0], x[:, 1]
    first = np.nonzero(np.abs(R) > 1e-4)[0][0]; res = {}
    for t in tr:
        e = first + int((t['on'] - tr[0]['on']) * SR)
        onR = e - 3000 + int(np.argmax(np.abs(R[e - 3000:e + 3000]) > 1e-5))
        e2 = onR + SR
        onL = e2 - 3000 + int(np.argmax(np.abs(L[e2 - 3000:e2 + 8000]) > 1e-5))
        res.setdefault(t['n'], []).append(onL - onR - SR)
    rows[f.split('/')[-1]] = res
ns = sorted(next(iter(rows.values())))
print('N     ' + ''.join(f'{k:>16s}' for k in rows))
for n in ns:
    print(f'{n:3d}   ' + ''.join(f'{np.mean(r[n]):9.1f} ±{np.std(r[n]):4.1f}' for r in rows.values()))
