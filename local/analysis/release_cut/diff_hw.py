# 2 つの録音をサンプル単位でそろえ (相互相関)、20 ms ごとの RMS の差が大きい所を挙げる (2026-12-19)
#   python diff_hw.py 基準.wav 比べる.wav [秒の始め 終わり]
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compare_env import raw
a, sr = raw(sys.argv[1]); b, _ = raw(sys.argv[2]); a = a.mean(1); b = b.mean(1)
on = lambda x: int(np.argmax(np.abs(x) > np.abs(x).max() * 0.05))
oa, ob = on(a), on(b); seg = slice(0, sr * 2)
x = a[oa:oa + sr * 2]; best = (0, -1)
for d in range(-400, 401):
    y = b[ob + d:ob + d + sr * 2]
    c = np.dot(x, y) / (np.linalg.norm(x) * np.linalg.norm(y) + 1e-12)
    if c > best[1]: best = (d, c)
sh = ob + best[0] - oa; print('ずれ', sh, 'サンプル 相関', round(best[1], 4))
b = b[sh:] if sh >= 0 else np.concatenate([np.zeros(-sh), b])
n = min(len(a), len(b)); a, b = a[:n], b[:n]
hop = sr // 50; t0 = float(sys.argv[3]) if len(sys.argv) > 3 else 0; t1 = float(sys.argv[4]) if len(sys.argv) > 4 else n / sr
rows = []
for i in range(int(t0 * sr), int(t1 * sr) - hop, hop):
    ra = np.sqrt(np.mean(a[i:i+hop] ** 2)) + 1e-9; rb = np.sqrt(np.mean(b[i:i+hop] ** 2)) + 1e-9
    rows.append(((i - oa) / sr, 20 * np.log10(rb / ra), 20 * np.log10(ra)))
rows.sort(key=lambda r: r[1])
print('比べる方が小さい所 (最初の音からの秒、差 dB、基準の大きさ dB):')
for r in rows[:15]: print('  %7.2f  %6.1f  %6.1f' % r)
d = np.array([r[1] for r in rows]); print('差の中央 %.2f dB、-6 dB 以下の 20 ms の数 %d / %d' % (np.median(d), np.sum(d < -6), len(d)))
