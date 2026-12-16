#!/usr/bin/env python3
"""XG の CC73 (Attack Time) / CC72 (Release Time) の効き方を MU1000 と 8850 で測る (第 112 回)。
Saw Lead (81) と Strings (48) の C4、1.0 秒鳴らして離し、2.0 秒待つ。立ち上がり = 打鍵から、鳴っている間の山の 3 dB 下に届くまで (秒)、
余韻 = 離してから、離した時の大きさの 20 dB 下まで (秒)。10 ms ごとの大きさ (左右の合計)。

    local/venv/bin/python cc_env.py      → results/cc_env.json
"""
import json
import numpy as np
import dual as D

VALS = (0, 32, 64, 96, 127)
SLOT = 3.0

if __name__ == '__main__':
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == 'release':      # CC72 だけ細かく (Saw Lead / Strings / Piano)
        plan = [(pc, 72, v) for pc in (0x51, 0x30, 0x00) for v in (0, 16, 32, 48, 56, 64, 72, 80, 88, 96, 112, 127)]
    else:
        plan = [(pc, cc, v) for pc in (0x51, 0x30) for cc in (73, 72) for v in VALS]
    ev = [(-1.0, bytes.fromhex('b0 5b 00')), (-0.98, bytes.fromhex('b0 5d 00')), (-0.96, bytes.fromhex('b0 5e 00'))]
    for k, (pc, cc, v) in enumerate(plan):
        t = k * SLOT
        ev += [(t, bytes([0xc0, pc])), (t + 0.01, bytes.fromhex('b0 48 40')), (t + 0.02, bytes.fromhex('b0 49 40')), (t + 0.03, bytes([0xb0, cc, v])),
               (t + 0.1, bytes.fromhex('90 3c 64')), (t + 1.1, bytes.fromhex('80 3c 00')), (t + 2.95, bytes.fromhex('b0 78 00'))]
    r = D.run('cc_env_' + str(len(plan)), ev, len(plan) * SLOT + 0.5, setup_wait=2.0)
    out = {}
    for dev, a in r.items():
        p = np.sum(a ** 2, 1)
        n = len(p) // 320
        e = 10 * np.log10(p[:n * 320].reshape(n, 320).mean(1) + 1e-20)
        for k, (pc, cc, v) in enumerate(plan):
            i0 = int((0.42 + k * SLOT + 0.1) * 100)
            i1 = i0 + 100
            on = e[i0:i1]
            pk = on.max()
            att = int(np.argmax(on >= pk - 3)) * 0.01
            rel_seg = e[i1:i1 + 185]
            below = np.nonzero(rel_seg < e[i1 - 1] - 20)[0]
            rel = float(below[0] * 0.01) if len(below) else 1.85
            out.setdefault(f'{pc} {cc} {v}', {})[dev] = dict(attack=att, release=rel)
    json.dump(out, open('results/cc_env%s.json' % ('_release' if plan[0][1] == 72 and len(plan) > 20 else ''), 'w'), indent=1)
    for k in out:
        m, s = out[k]['mu'], out[k]['sc']
        print(f"{k:10s} 立ち上がり MU {m['attack']:.2f} / SC {s['attack']:.2f}   余韻 MU {m['release']:.2f} / SC {s['release']:.2f}")
