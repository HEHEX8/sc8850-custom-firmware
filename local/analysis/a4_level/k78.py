#!/usr/bin/env python3
"""録音を元の録音 (SMF Capture Studio) と時間合わせして、A04 の鍵 78 (51.25〜52.25 秒、740 Hz) の山を出す。
    local/venv/bin/python local/analysis/a4_level/k78.py 録音.wav ...
"""
import sys
import numpy as np
from scipy.io import wavfile
from scipy.signal import correlate

ORIG = '/Volumes/SSD_E/DAM-G70_Analysis/dam_g70/RecSample/SC-8850/380945 - Dimension tripper!!!!.wav'


def ld(p):
    sr, x = wavfile.read(p)
    x = x.astype(float).mean(1)
    return sr, x / np.abs(x).max()


def env(x, sr):
    h = sr // 100
    n = len(x) // h
    return np.sqrt((x[:n * h].reshape(n, h) ** 2).mean(1))


def peak(x, sr, t, lo=728, hi=752):
    seg = x[int(t * sr):int(t * sr) + sr // 2]
    w = np.hanning(len(seg))
    f = np.fft.rfftfreq(len(seg), 1 / sr)
    s = 20 * np.log10(abs(np.fft.rfft(seg * w)) / w.sum() * 2 + 1e-12)
    return s[(f > lo) & (f < hi)].max()


sr, b = ld(ORIG)
eb = env(b[:60 * sr], sr)
ref = np.mean([peak(b, sr, t) for t in np.arange(51.25, 52.3, 0.25)])
print(f'元の録音 {ref:6.1f}')
for p in sys.argv[1:]:
    _, a = ld(p)
    ea = env(a, sr)
    c = correlate(ea - ea.mean(), eb - eb.mean(), 'full')
    lag = (c.argmax() - (len(eb) - 1)) / 100
    v = np.mean([peak(a, sr, t + lag) for t in np.arange(51.25, 52.3, 0.25)])
    print(f'{p.split("/")[-1]:24s} {v:6.1f}  (元との差 {v - ref:+5.1f}、ずれ {lag:.2f} 秒)')
