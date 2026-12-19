# 映像のフレームレートを測るための試しの素材 (2026-12-19)。160x64 の白黒 PNG の連番を work/<名前>/ に作る。
#   <PIL のある python> local/analysis/video_fps/make_clips.py
#   plasma: 濃淡の動く模様をベイヤー 4x4 でディザリング (1 行の境目が 100 を超える、書き換えがほぼ全面)
#   fsdither: 同じ模様を誤差拡散で (境目が不規則)
#   badapple: Bad Apple の一番重い 10 秒 (今の符号のバイト数で選ぶ)
import os, sys
import numpy as np
from PIL import Image
HERE = os.path.dirname(os.path.abspath(__file__))
W, H, FPS, SEC = 160, 64, 30, 10
B4 = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) / 16.0


def plasma(t):
    y, x = np.mgrid[0:H, 0:W].astype(float)
    v = (np.sin(x / 9 + t * 2.1) + np.sin(y / 5 - t * 1.3) + np.sin((x + y) / 13 + t * 0.7)
         + np.sin(np.hypot(x - 80 - 40 * np.sin(t * .5), y - 32) / 6 - t * 3))
    return (v + 4) / 8


def save(name, frames):
    d = os.path.join(HERE, 'work', name)
    os.makedirs(d, exist_ok=True)
    for k, f in enumerate(frames):
        Image.fromarray(np.where(f, 0, 255).astype(np.uint8)).save(os.path.join(d, f'{k:04d}.png'))


def fs(g):
    g = g.copy(); out = np.zeros_like(g, dtype=bool)
    for yy in range(H):
        for xx in range(W):
            o = g[yy, xx] < 0.5; out[yy, xx] = o
            e = g[yy, xx] - (0.0 if o else 1.0)
            if xx + 1 < W: g[yy, xx + 1] += e * 7 / 16
            if yy + 1 < H:
                if xx: g[yy + 1, xx - 1] += e * 3 / 16
                g[yy + 1, xx] += e * 5 / 16
                if xx + 1 < W: g[yy + 1, xx + 1] += e / 16
    return out


n = FPS * SEC
save('plasma', [plasma(k / FPS) < np.tile(B4, (H // 4, W // 4)) for k in range(n)])
save('fsdither', [fs(plasma(k / FPS)) for k in range(n)])
print('作った: plasma, fsdither')
