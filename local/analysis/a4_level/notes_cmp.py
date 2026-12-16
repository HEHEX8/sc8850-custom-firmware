#!/usr/bin/env python3
"""A04 (ポート A ch 4) の 0.4 秒以上の音ごとに、基音の山を 2 つの録音で比べる (時間は包絡の相互相関で合わせる)。
    local/venv/bin/python local/analysis/a4_level/notes_cmp.py 正常.wav [元.wav] [終わり秒]
"""
import sys
import numpy as np
from scipy.io import wavfile
from scipy.signal import correlate
sys.path.insert(0, __file__.split('/local/')[0] + '/local/analysis/scr5_compare')
sys.argv, A = sys.argv[:1], sys.argv[1:]
import dual as D  # noqa: E402

SONG = '/Volumes/SSD_E/DAM-G70_Analysis/dam_g70/RecSample/380945 - Dimension tripper!!!!.mid'
ORIG = A[1] if len(A) > 1 and A[1] else '/Volumes/SSD_E/DAM-G70_Analysis/dam_g70/RecSample/SC-8850/380945 - Dimension tripper!!!!.wav'
END = float(A[2]) if len(A) > 2 else 1e9


def ld(p):
    sr, x = wavfile.read(p)
    x = x.astype(float).mean(1)
    return sr, x / np.abs(x).max()


def env(x, sr):
    h = sr // 100
    n = len(x) // h
    return np.sqrt((x[:n * h].reshape(n, h) ** 2).mean(1))


def peak(x, sr, t0, t1, f0):
    seg = x[int(t0 * sr):int(t1 * sr)]
    w = np.hanning(len(seg))
    f = np.fft.rfftfreq(len(seg), 1 / sr)
    s = 20 * np.log10(abs(np.fft.rfft(seg * w)) / w.sum() * 2 + 1e-12)
    return s[(f > f0 * 0.985) & (f < f0 * 1.015)].max()


# A04 の音 (ポルタメントでつながるので、次のノート・オンかノート・オフまで)
notes, on = [], {}
for t, b, p in D.events_with_port(SONG):
    if p != 0 or b[0] & 15 != 3 or b[0] & 0xf0 not in (0x80, 0x90):
        continue
    if b[0] & 0xf0 == 0x90 and b[2]:
        on[b[1]] = t
    elif b[1] in on:
        notes.append((on.pop(b[1]), t, b[1]))
notes = [n for n in sorted(notes) if n[1] - n[0] >= 0.4 and n[0] < END]
sr, a = ld(A[0])
_, b = ld(ORIG)
L = int(min(len(a), len(b), (END + 5) * sr))
ea, eb = env(a[:L], sr), env(b[:L], sr)
c = correlate(ea - ea.mean(), eb - eb.mean(), 'full')
lag = (c.argmax() - (len(eb) - 1)) / 100
# 曲の時刻 → 元の録音の時刻: 最初のノートで合わせる (元は最初のノートが 0.5 秒)
first = min(t for t, bb, p in D.events_with_port(SONG) if bb[0] & 0xf0 == 0x90 and bb[2])
print(f'ずれ {lag:.2f} 秒、A04 の音 {len(notes)} 個 (正常 / 元 / 差)')
for t0, t1, k in notes:
    f0 = 440 * 2 ** ((k - 69) / 12)
    to = t0 - first + 0.5 + 0.08
    x = peak(a, sr, to + lag, to + lag + min(t1 - t0, 1.5), f0)
    y = peak(b, sr, to, to + min(t1 - t0, 1.5), f0)
    print(f' {t0:7.2f} 鍵 {k:3d} {x:6.1f} {y:6.1f} {y - x:+6.1f}')
