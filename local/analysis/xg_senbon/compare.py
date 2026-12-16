#!/usr/bin/env python3
"""千本桜: MU1000 の録音とエミュの各状態を、時間を合わせて帯域ごとに比べる (第 110 回)。

    local/venv/bin/python local/analysis/xg_senbon/compare.py 名前...      (local/analysis/xg_senbon/名前.wav、基準は mu1000.wav)
音量は全体の RMS でそろえてから比べる (MU1000 の録音の大きさは別の機材なので)。
"""
import os
import sys
import wave
import numpy as np

D = os.path.dirname(os.path.abspath(__file__))
EDGES = [60, 120, 250, 500, 1000, 2000, 4000, 8000, 16000]


def rd(n):
    w = wave.open(f'{D}/{n}.wav')
    return np.frombuffer(w.readframes(w.getnframes()), '<i2').reshape(-1, w.getnchannels()).astype(float).mean(1) / 32768


def lag(a, b, secs=60):
    n = 1 << 23
    k = min(len(a), len(b), 32000 * secs)
    c = np.fft.irfft(np.fft.rfft(a[:k], n) * np.conj(np.fft.rfft(b[:k], n)), n)
    c = np.r_[c[-96000:], c[:96000]]
    return int(np.argmax(c)) - 96000


def spec(x, seg=8192):
    n = (len(x) - seg) // (seg * 2)
    f = np.lib.stride_tricks.sliding_window_view(x, seg)[::seg * 2][:n]
    return (np.abs(np.fft.rfft(f * np.hanning(seg), axis=1)) ** 2).sum(0)



def main():
    fr = np.fft.rfftfreq(8192, 1 / 32000)
    ref = rd('mu1000')
    pr = spec(ref / np.sqrt(np.mean(ref ** 2)))
    print('名前'.ljust(22), 'ずれ(ms)', '  '.join(f'{lo}-{hi}' for lo, hi in zip(EDGES, EDGES[1:])), '(MU1000 との差 dB、音量をそろえて)')
    for n in sys.argv[1:]:
        x = rd(n)
        k = lag(ref, x)
        y = x[max(0, -k):] if k < 0 else np.r_[np.zeros(k), x]
        p = spec(y / np.sqrt(np.mean(y ** 2)))
        m = min(len(p), len(pr))
        print(n.ljust(22), f'{-k / 32:7.1f}', '  '.join(f'{10 * np.log10(p[(fr >= lo) & (fr < hi)].sum() / pr[(fr >= lo) & (fr < hi)].sum()):+5.1f}' for lo, hi in zip(EDGES, EDGES[1:])))


if __name__ == '__main__':
    main()
