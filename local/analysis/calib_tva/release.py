#!/usr/bin/env python3
"""離鍵のあとの包絡を 1 周期 (Sine Wave の鍵 60 は約 122 標本) ごとの最大で並べ、実機とエミュを比べる (第 117 回)。
    local/venv/bin/python local/analysis/calib_tva/release.py 音の番号 work/emu.npy work/hw1.npy ..."""
import sys
import numpy as np
sys.path.insert(0, __file__.rsplit('/', 1)[0])
import compare as C
k = int(sys.argv[1]); W = 61
for f in sys.argv[2:]:
    x = np.load(f).astype(np.float64)[:, 0]; o = C.onsets(np.load(f))[k]
    base = np.abs(x[o + 20000:o + 30000]).max()
    off = o + 32000 - 3 * W
    env = [np.abs(x[off + i * W:off + (i + 1) * W]).max() / base for i in range(24)]
    print(f'{f.split("/")[-1]:9s}', ' '.join(f'{20 * np.log10(v + 1e-9):6.1f}' for v in env))
