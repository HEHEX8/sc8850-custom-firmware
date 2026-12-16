"""録音を鳴っている区間に分け、区間ごとの時刻・基音 (最大の山)・重心・音量を出す"""
import sys
import numpy as np
from scipy.io import wavfile
sr, a = wavfile.read(sys.argv[1])
th = float(sys.argv[2]) if len(sys.argv) > 2 else 0.03
m = a.astype(float).mean(1)
m /= np.abs(m).max() or 1
env = np.convolve(np.abs(m), np.ones(160) / 160, 'same')
on = np.where(env > env.max() * th)[0]
seg, s, p = [], on[0], on[0]
for i in on[1:]:
    if i - p > sr * 0.05:
        seg.append((s, p))
        s = i
    p = i
seg.append((s, p))
for s, e in seg:
    x = m[s:min(e, s + sr // 4)]
    if len(x) < 400:
        continue
    f = np.abs(np.fft.rfft(x * np.hanning(len(x)), 1 << 16))
    fr = np.fft.rfftfreq(1 << 16, 1 / sr)
    band = (fr > 30) & (fr < 4000)
    k = np.argmax(f * band)
    cen = (f * fr).sum() / f.sum()
    print(f'{s / sr:6.2f}〜{e / sr:6.2f}s  山 {fr[k]:7.1f} Hz  重心 {cen:6.0f} Hz  {20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12):6.1f} dB')
