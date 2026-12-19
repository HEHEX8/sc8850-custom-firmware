# 録音のプツッ (高い帯域の急な立ち上がり) の時刻を拾い、曲のどの出来事と重なるかを見る (2026-12-19)
#   python clicks.py 録音 基準の録音 曲.mid
import sys, numpy as np
from compare_env import raw
import smfnotes as S
def flux(f):
    a, sr = raw(f); a = a.mean(1); m = np.abs(a); on = int(np.argmax(m > m.max() * 0.05))
    x = a[on - int(12.67 * sr):]                       # 曲の時刻 0 にそろえる (A03 の最初の音が 12.67 秒)
    n = 256; hop = 64; win = np.hanning(n)
    S_ = np.array([np.abs(np.fft.rfft(x[k:k + n] * win))[40:] for k in range(0, len(x) - n, hop)])   # 約 5 kHz 以上
    e = np.log10(S_.sum(1) + 1e-9)
    return e, hop / sr
e1, dt = flux(sys.argv[1]); e0, _ = flux(sys.argv[2]); n = min(len(e1), len(e0))
d1 = np.diff(e1[:n]); d0 = np.diff(e0[:n])
thr = np.percentile(d0, 99.5)                          # 基準 (起きない方) の上位 0.5 % より強い立ち上がり
ev = S.read(sys.argv[3])
on_t = {}
for e in ev:
    if e[4] == 'ch' and e[5] >> 4 in (8, 9):
        key = f"{'ABCD'[e[3] % 4]}{(e[5] & 15) + 1:02d}{'on' if e[5] >> 4 == 9 and e[6][1] else 'off'}"
        on_t.setdefault(key, []).append(e[0])
cl = []; last = -1
for k in np.where(d1 > thr)[0]:
    t = (k + 1) * dt
    if t - last > 0.02 and 12.5 < t < 25: cl.append(t); last = t
base = [(k + 1) * dt for k in np.where(d0 > thr)[0] if 12.5 < (k + 1) * dt < 25]
print(f'プツッの数: 起きる方 {len(cl)}、起きない方 {len(base)} (同じしきい値)')
from collections import Counter
hit = Counter()
for t in cl:
    near = sorted({k for k, ts in on_t.items() for u in ts if abs(u - t) < 0.012})
    for k in near: hit[k] += 1
    print(f'  {t:7.3f}  ', ' '.join(near))
print('近くの出来事の回数:', hit.most_common(12))
