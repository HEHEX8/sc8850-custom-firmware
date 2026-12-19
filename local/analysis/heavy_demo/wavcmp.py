#!/usr/bin/env python3
"""録音を「正しい音」(速い CPU のエミュ、XPTRACE_CPUSCALE=16) と比べる (2026-12-19)。

    local/venv/bin/python local/analysis/heavy_demo/wavcmp.py 正しい音.wav 比べる.wav [...]

出すもの:
  - 1 秒ごとの対数スペクトル (10 ms ごと) の相関の中央 / 最小 (1 に近いほど正しい音と同じ)
  - 拍 (6 Hz = 360 BPM) と 16 分 (24 Hz) の刻みの強さ: 音の立ち上がりの強さ (スペクトルの増え) の周波数の山の高さ ÷ 周りの中央
    (リズムが崩れると小さくなる)
"""
import sys
import numpy as np


def load(f):
    from scipy.io import wavfile                 # 実機の録音 (WAVE_FORMAT_EXTENSIBLE) も読める
    sr, x = wavfile.read(f)
    x = x.astype(float)
    return (x.mean(1) if x.ndim > 1 else x), sr


def spec(x, sr):
    n, h = 1024, sr // 100
    fr = np.lib.stride_tricks.sliding_window_view(x, n)[::h] * np.hanning(n)
    return np.log(np.abs(np.fft.rfft(fr))[:, :400] + 1e-3)


def onset(x, sr):
    a = np.abs(x)
    i = np.argmax(a > a.max() * 0.05)
    return i


def beat(S):
    flux = np.maximum(np.diff(S, axis=0), 0).sum(1)
    flux -= flux.mean()
    f = np.abs(np.fft.rfft(flux * np.hanning(len(flux))))
    fr = np.fft.rfftfreq(len(flux), 0.01)

    def pk(hz, lo, hi):
        i = np.argmin(abs(fr - hz))
        return f[i - 3:i + 4].max() / np.median(f[(fr > lo) & (fr < hi)])
    return pk(6.0, 1, 20), pk(24.0, 10, 40)


ref, sr = load(sys.argv[1])
R = spec(ref[onset(ref, sr):], sr)
print(f'{"":34s} 相関 中央 / 最小    拍 6 Hz   16 分 24 Hz')
for f in sys.argv[1:]:
    x, s2 = load(f)
    if s2 != sr:                                   # 実機の録音 (48 kHz) は正しい音の速さに直す
        from scipy.signal import resample_poly
        x = resample_poly(x, sr, s2)
    Sx = spec(x[onset(x, sr):], sr)
    m = min(len(Sx), len(R)) - 300
    cs = [np.corrcoef(Sx[i:i + 100].ravel(), R[i:i + 100].ravel())[0, 1] for i in range(100, m, 100)]
    b6, b24 = beat(Sx[100:m])
    print(f'{f.split("/")[-1]:34s} {np.median(cs):.3f} / {min(cs):.3f}     {b6:6.1f}    {b24:6.1f}')
