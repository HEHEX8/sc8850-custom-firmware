#!/usr/bin/env python3
"""rec/名前_sc.wav と rec/名前_r5.wav を比べる: 時間合わせ、音量差、帯域ごとの差 (全体の音量をそろえた後)、
左右の差、波形の相関 (同じサンプルを鳴らしているかの目安)、音の長さ (エンベロープ) の相関。

    local/venv/bin/python local/analysis/scr5_compare/compare.py [-p 基準 相手] 名前 [名前 ...]

機器は sc (SC-8850) / r5 (03-SC-R5) / pro (SC-88Pro)。既定は sc と r5。差は「相手 − 基準」
"""
import os
import sys

import numpy as np
from scipy.io import wavfile
from scipy.signal import correlate, welch

HERE = os.path.dirname(os.path.abspath(__file__))
BANDS = [(20, 150), (150, 500), (500, 2000), (2000, 6000), (6000, 16000)]


def load(name, dev):
    sr, x = wavfile.read(f'{HERE}/rec/{name}_{dev}.wav')
    return sr, x.astype(np.float64)


def env(m, sr, hop):
    n = len(m) // hop
    return np.sqrt((m[:n * hop] ** 2).reshape(n, hop).mean(1))


def align(a, b, sr):
    """b を a に合わせるずれ (サンプル)。エンベロープで粗く、波形で細かく"""
    hop = sr // 1000
    ea, eb = env(a.mean(1), sr, hop), env(b.mean(1), sr, hop)
    c = correlate(ea - ea.mean(), eb - eb.mean(), mode='full', method='fft')
    lag = (np.argmax(c) - (len(eb) - 1)) * hop
    # 波形で ±2 ms を細かく
    ma, mb = a.mean(1), np.roll(b.mean(1), lag)
    best = max(range(-2 * hop, 2 * hop + 1), key=lambda d: np.dot(ma, np.roll(mb, d)))
    return lag + best


def db(v):
    return 20 * np.log10(max(v, 1e-12))


def compare(name, da='sc', dbv='r5'):
    sr, a = load(name, da)
    _, b = load(name, dbv)
    n = min(len(a), len(b))
    a, b = a[:n], b[:n]
    lag = align(a, b, sr)
    b = np.roll(b, lag, axis=0)
    act = env(a.mean(1), sr, sr // 100) > 10 ** (-60 / 20)         # 鳴っている 10 ms の区間
    idx = np.repeat(act, sr // 100)
    idx = np.concatenate([idx, np.zeros(len(a) - len(idx), bool)])
    if idx.sum() < sr // 10:
        return None
    A, B = a[idx], b[idx]
    ra, rb = np.sqrt((A ** 2).mean()), np.sqrt((B ** 2).mean())
    lv = db(rb) - db(ra)
    # 帯域ごと (全体の音量をそろえた後の差: 正なら 03-SC-R5 のほうがその帯域が強い)
    f, pa = welch(A.mean(1), sr, nperseg=4096)
    _, pb = welch(B.mean(1), sr, nperseg=4096)
    pa, pb = pa / pa.sum(), pb / pb.sum()
    bands = [10 * np.log10(pb[(f >= lo) & (f < hi)].sum() / max(pa[(f >= lo) & (f < hi)].sum(), 1e-20)) for lo, hi in BANDS]
    cen = [float((f * p).sum() / p.sum()) for p in (pa, pb)]
    # 左右 (R − L の dB) の差
    lr = [db(np.sqrt((X[:, 1] ** 2).mean())) - db(np.sqrt((X[:, 0] ** 2).mean())) for X in (A, B)]
    # 波形の相関 (音量をそろえて): 1 に近ければ同じ波形
    wc = float(np.dot(A.ravel(), B.ravel()) / np.sqrt(np.dot(A.ravel(), A.ravel()) * np.dot(B.ravel(), B.ravel())))
    ea, eb = env(a.mean(1), sr, sr // 100), env(b.mean(1), sr, sr // 100)
    ec = float(np.corrcoef(ea, eb)[0, 1])
    return dict(lag_ms=lag / sr * 1000, level_db=lv, bands=bands, centroid=cen, lr=lr, wave_corr=wc, env_corr=ec)


if __name__ == '__main__':
    names, pair = sys.argv[1:], ('sc', 'r5')
    if names[:1] == ['-p']:
        pair, names = tuple(names[1:3]), names[3:]
    print(f'{pair[1]} − {pair[0]}')
    print('名前        ずれms  音量差dB  帯域差dB (<150 / 150-500 / 500-2k / 2k-6k / 6k-)  重心Hz 基準→相手 左右dB 基準→相手  波形相関 包絡相関')
    for n in names:
        r = compare(n, *pair)
        if r is None:
            print(f'{n:10s} 無音')
            continue
        print(f'{n:10s} {r["lag_ms"]:6.1f} {r["level_db"]:+8.1f}   ' + ' '.join(f'{v:+5.1f}' for v in r['bands'])
              + f'   {r["centroid"][0]:5.0f}→{r["centroid"][1]:5.0f}   {r["lr"][0]:+5.1f}→{r["lr"][1]:+5.1f}'
              + f'   {r["wave_corr"]:6.2f}  {r["env_corr"]:6.2f}')
