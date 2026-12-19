# A03 の離鍵のうち、後ろ 150 ms に A03 の打鍵が無い所で、離鍵の後の減り方を 2 つの録音で比べる (2026-12-19)
#   python release_tail.py 曲.mid パート文字 チャンネル 基準 比べる
import sys, os, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from compare_env import raw
import smfnotes as S
mid, P, C, fa, fb = sys.argv[1], sys.argv[2], int(sys.argv[3]), sys.argv[4], sys.argv[5]
ev = S.read(mid)
ons = [e[0] for e in ev if e[4] == 'ch' and 'ABCD'[e[3] % 4] == P and (e[5] & 15) + 1 == C and e[5] >> 4 == 9 and e[6][1]]
offs = sorted(set(round(e[0], 3) for e in ev if e[4] == 'ch' and 'ABCD'[e[3] % 4] == P and (e[5] & 15) + 1 == C
                  and (e[5] >> 4 == 8 or (e[5] >> 4 == 9 and not e[6][1]))))
first_on = min(e[0] for e in ev if e[4] == 'ch' and e[5] >> 4 == 9 and e[6][1])
free = [t for t in offs if not any(t < o < t + 0.15 for o in ons)]
a, sr = raw(fa); b, _ = raw(fb); a = a.mean(1); b = b.mean(1)
on = lambda x: int(np.argmax(np.abs(x) > np.abs(x).max() * 0.05))
oa, ob = on(a), on(b)
def rms(x, o, t0, t1):
    i0 = o + int((t0 - first_on) * sr); i1 = o + int((t1 - first_on) * sr)
    return 20 * np.log10(np.sqrt(np.mean(x[i0:i1] ** 2)) + 1e-9)
print(f'離鍵の後が空く所 {len(free)} か所 (秒は曲の時刻)')
print('   時刻   直前20ms(基準/比べ)   後0-50ms     後50-120ms   (差)')
for t in free:
    r = [(rms(a, oa, t + x, t + y), rms(b, ob, t + x, t + y)) for x, y in ((-0.02, 0), (0, 0.05), (0.05, 0.12))]
    print(f'  {t:7.3f}  {r[0][0]:6.1f}/{r[0][1]:6.1f}   {r[1][0]:6.1f}/{r[1][1]:6.1f}   {r[2][0]:6.1f}/{r[2][1]:6.1f}   ({r[2][1]-r[2][0]:+5.1f})')
