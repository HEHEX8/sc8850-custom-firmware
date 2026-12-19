# 全面反転を使うと、映像全体でどれだけ減るか (2026-12-19)。local/venv/bin/python inv_gain.py FRAMES.npz
import sys, os
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../tools/custom')]
import numpy as np, sc8850_bitmapfx as FX
bufs = [bytes(b) for b in np.load(sys.argv[1])['bufs']]
a = b = 0; used = []; big = []
for k in range(1, len(bufs)):
    x = sum(map(len, FX.frame_messages_mixed(bufs[k - 1], bufs[k], allow_inv=False)))
    st = {}; y = sum(map(len, FX.frame_messages_mixed(bufs[k - 1], bufs[k], stats=st)))
    a += x; b += y
    if st: used.append(k); big.append((x - y, k, x, y))
print(f'{len(bufs) - 1} コマ: 反転なし {a} B、反転あり {b} B ({(1 - b / a) * 100:.1f} % 減)、反転を使ったコマ {len(used)}')
for d, k, x, y in sorted(big, reverse=True)[:10]:
    print(f'  コマ {k}: {x} → {y} B')
