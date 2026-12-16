#!/usr/bin/env python3
"""stim_off の録音から、試行ごとに (左の減り始め − 右の鳴り始め) を標本で出す (第 117 回)。
左の鳴り始め (離鍵の 1 s 前) も出し、左の鳴り始め → 減り始めの間隔も並べる。
減り始め: 左を復調して標本ごとの振幅を出し、保持より 1.5 dB 下がる点 (1 周期の平均の中心、線形補間)。
    local/venv/bin/python local/analysis/calib_tva/meas_off.py stim_off.mid.json work/off_emu.npy work/off_hw1.npy ..."""
import json, sys
import numpy as np
SR = 32000; F = 261.6256; P = SR / F
tr = json.load(open(sys.argv[1]))['trials']
for f in [a for a in sys.argv[2:] if not a.startswith('--')]:
    x = np.load(f).astype(np.float64); L, R = x[:, 0], x[:, 1]
    nzL = np.nonzero(np.abs(L) > 1e-4)[0]; first = nzL[0]
    res = []
    for k, t in enumerate(tr):
        exp = first + int((t['on'] - tr[0]['on']) * SR)
        seg = np.abs(L[exp - 3000:exp + 3000]); onL = exp - 3000 + int(np.argmax(seg > 1e-5))
        o2 = onL + SR + int(t.get('d', 0) * SR)
        r = np.abs(R[o2 - 4000:o2 + 4000]); onR = o2 - 4000 + int(np.argmax(r > 1e-5))
        # 復調 (鍵 60 の周波数を掛けて 1 周期の移動平均) で標本ごとの振幅を出し、保持から 1.5 dB 下がる点を線形補間で
        n0 = onR - 3000; seg = L[n0:n0 + 9000]
        z = seg * np.exp(-2j * np.pi * F * np.arange(len(seg)) / SR)
        w = int(round(P)); amp = np.abs(np.convolve(z, np.ones(w) / w, 'valid')) * 2   # 窓の頭の位置 = 中心 - w/2
        base = np.median(amp[:2000]); db = 20 * np.log10(amp / base + 1e-12)
        i = int(np.argmax(db < -1.5)); fr = (db[i - 1] + 1.5) / (db[i - 1] - db[i])
        dec = n0 + i - 1 + fr + w / 2
        res.append((t['order'], dec - onR, onR - onL))
    if '--each' in sys.argv[2:]:
        print(f.split('/')[-1], '試行ごとの 減り始め−目印:', ' '.join(f'{r[1]:.0f}' for r in res))
    for o in 'AB':
        v = np.array([r[1:] for r in res if r[0] == o])
        print(f'{f.split("/")[-1]:12s} 順 {o}: 減り始め−目印 {v[:, 0].mean():7.1f} ±{v[:, 0].std():5.1f}  目印−左の頭 {v[:, 1].mean():7.1f} ±{v[:, 1].std():5.1f} (標本)')
