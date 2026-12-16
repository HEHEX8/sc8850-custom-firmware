#!/usr/bin/env python3
"""実機の録音 (rec.py) の 2 つの状態を、帯域ごとの長時間平均で比べる (第 108 回)。エミュの予想と同じ帯域の分け方。

    local/venv/bin/python local/analysis/xg_hw/compare.py 名前A 名前B
"""
import os
import sys
import numpy as np

D = os.path.abspath(__file__).split('/local/')[0] + '/local/hwtest/xgdata/'


def rd(path):
    b = open(path, 'rb').read()
    i = b.index(b'data') + 8
    v = np.frombuffer(b[i:], np.uint8)
    v = v[:len(v) // 6 * 6].reshape(-1, 3).astype(np.int32)
    x = v[:, 0] | v[:, 1] << 8 | v[:, 2] << 16
    x = np.where(x >= 1 << 23, x - (1 << 24), x).astype(float) / 2 ** 23
    return x.reshape(-1, 2).mean(1)


def spec(x, seg=8192):
    n = (len(x) - seg) // (seg * 2)
    fr_ = np.lib.stride_tricks.sliding_window_view(x, seg)[::seg * 2][:n]
    return (np.abs(np.fft.rfft(fr_ * np.hanning(seg), axis=1)) ** 2).sum(0), np.fft.rfftfreq(seg, 1 / 32000)


def align(a, b):
    n = 1 << 22
    k = min(len(a), len(b), 32000 * 60)
    c = np.fft.irfft(np.fft.rfft(a[:k], n) * np.conj(np.fft.rfft(b[:k], n)), n)
    c = np.r_[c[-64000:], c[:64000]]
    return int(np.argmax(c)) - 64000


for song, edges in (('railgun', [60, 120, 250, 500, 1000, 2000, 4000, 8000, 16000]), ('plastic', [60, 250, 1000, 4000, 16000])):
    a, b = rd(f'{D}{sys.argv[1]}_{song}.wav'), rd(f'{D}{sys.argv[2]}_{song}.wav')
    lag = align(a, b)
    if lag > 0:
        a = a[lag:]
    else:
        b = b[-lag:]
    m = min(len(a), len(b))
    a, b = a[:m], b[:m]
    pa, fr = spec(a)
    pb, _ = spec(b)
    db = lambda v: 20 * np.log10(np.sqrt(np.mean(v ** 2)) + 1e-12)
    print(f'{song}: ずれ {lag} 標本、RMS {db(a):.2f} / {db(b):.2f} dB、帯域 (B − A):',
          '  '.join(f'{lo}-{hi} {10 * np.log10(pb[(fr >= lo) & (fr < hi)].sum() / pa[(fr >= lo) & (fr < hi)].sum()):+.2f}' for lo, hi in zip(edges, edges[1:])))
