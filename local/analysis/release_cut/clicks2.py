# 和音の間のプツッ: 高い帯域 (約 5 kHz 以上) の急な立ち上がりのうち、A03 の打鍵から 30 ms 以上離れたものを数える (2026-12-19)
#   python clicks2.py 曲.mid 録音...
import sys, numpy as np
from compare_env import raw
import smfnotes as S
ev = S.read(sys.argv[1])
ons = np.array(sorted({round(e[0], 3) for e in ev if e[4] == 'ch' and 'ABCD'[e[3] % 4] == 'A' and (e[5] & 15) == 2
                       and e[5] >> 4 == 9 and e[6][1]}))
def flux(f):
    a, sr = raw(f); a = a.mean(1); m = np.abs(a); on = int(np.argmax(m > m.max() * 0.05))
    x = a[on - int(ons[0] * sr):]
    n = 256; hop = 64; win = np.hanning(n)
    S_ = np.array([np.abs(np.fft.rfft(x[k:k + n] * win))[40:] for k in range(0, min(len(x), int(25 * sr)) - n, hop)])
    e = np.log10(S_.sum(1) + 1e-9); return np.diff(e), hop / sr
for f in sys.argv[2:]:
    d, dt = flux(f); t = (np.arange(len(d)) + 1) * dt
    away = np.array([np.min(np.abs(ons - u)) > 0.03 for u in t]) & (t > ons[0]) & (t < 25)
    res = [int(np.sum((d > th) & away)) for th in (0.3, 0.5, 0.8)]
    print(f'{f.split("/")[-1]:40s} 和音の間の立ち上がり (強さ 0.3 / 0.5 / 0.8 以上): {res}')
