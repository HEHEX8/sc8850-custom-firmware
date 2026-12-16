#!/usr/bin/env python3
"""stim_on の録音から、種類ごとに (右の頭 − 左の頭 − 32000) を出す (第 117 回)。頭 = 0 でない最初の標本。
    local/venv/bin/python local/analysis/calib_tva/meas_on.py stim_on.mid.json work/on_emu.npy work/on_hw1.npy ..."""
import json, sys
import numpy as np
SR = 32000
tr = json.load(open(sys.argv[1]))['trials']
for f in sys.argv[2:]:
    x = np.load(f).astype(np.float64); L, R = x[:, 0], x[:, 1]
    first = np.nonzero(np.abs(L) > 1e-4)[0][0]; res = {}
    for t in tr:
        e = first + int((t['on'] - tr[0]['on']) * SR)
        onL = e - 3000 + int(np.argmax(np.abs(L[e - 3000:e + 3000]) > 1e-5))
        e2 = onL + SR
        onR = e2 - 3000 + int(np.argmax(np.abs(R[e2 - 3000:e2 + 3000]) > 1e-5))
        res.setdefault(t['kind'], []).append(onR - onL - SR)
    print(f'{f.split("/")[-1]:12s}', '  '.join(f'{k}: {np.mean(v):6.1f} ±{np.std(v):4.1f}' for k, v in res.items()))
