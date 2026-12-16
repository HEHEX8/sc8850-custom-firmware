#!/usr/bin/env python3
"""EQ の効きを、同じ音を左右に分けて同時に鳴らして測る。

    local/venv/bin/python local/analysis/dam_spec_r5/peq.py 音色 鍵 [鍵 ...]

A1 を左 (CC10 = 0)、A2 を右 (CC10 = 127) に置き、同じ音色・鍵を同時に鳴らす。
1 回目は A1 だけ EQ 入、2 回目は A2 だけ EQ 入。倍音ごとに (左 / 右) の差を取り、2 回の差の半分を EQ の効きとする
(左右の違いは打ち消し合う)。全体の EQ は高音 3 kHz +12 dB (40 02 03 = 4C)。
録り直しごとの揺れ (音色の位相・取り込みの長さ) に左右されない。
"""
import sys

import numpy as np

import au


def take(prog, key, eq1, ms=1000):
    cmds = au.INIT + ['dt1:40 02 03:4c', f'dt1:40 41 20:{eq1}', f'dt1:40 42 20:{"00" if eq1 == "01" else "01"}', 'wait:100']
    for ch, pan in ((0, 0), (1, 127)):
        cmds += [f'{0xc0 | ch:02x} {prog:02x}', f'{0xb0 | ch:02x} 0a {pan:02x}', f'{0xb0 | ch:02x} 5b 00', f'{0xb0 | ch:02x} 5d 00']
    cmds += ['wait:200', f'90 {key:02x} 64 91 {key:02x} 64', f'wait:{ms}', f'80 {key:02x} 00 81 {key:02x} 00', 'wait:300']
    sr, a = au.take(f'peq_{prog}_{key}_{eq1}', [('A', cmds)], ms / 1000 + 2)
    on = np.where(np.abs(a).max(1) > 10 ** (-70 / 20))[0]
    n = int(sr * 0.6)
    a = a[on[0]:on[0] + n] if len(on) else a[:0]
    a = np.pad(a, ((0, n - len(a)), (0, 0)))
    f = np.fft.rfftfreq(n, 1 / sr)
    s = [np.abs(np.fft.rfft(a[:, c] * np.hanning(n))) ** 2 for c in (0, 1)]
    return f, s


def harmonics(prog, key):
    f0 = 440 * 2 ** ((key - 69) / 12)
    f, s1 = take(prog, key, '01')
    _, s2 = take(prog, key, '00')
    top = 10 * np.log10(max(s1[0].max(), 1e-30))
    out = []
    for h in range(1, 64):
        fh = f0 * h
        if fh > 15000:
            break
        w = (f > fh - f0 * 0.15) & (f < fh + f0 * 0.15)
        p = [10 * np.log10(x[w].max() + 1e-30) for x in (s1[0], s1[1], s2[0], s2[1])]
        if min(p) < top - 60:  # ノイズに埋もれた倍音は除く
            continue
        out.append((fh, ((p[0] - p[1]) - (p[2] - p[3])) / 2))
    return out


if __name__ == '__main__':
    prog = int(sys.argv[1], 0)
    for key in map(int, sys.argv[2:]):
        print(f'音色 {prog:3d} 鍵 {key:3d}:', ' '.join(f'{fh / 1000:.1f}k{d:+.1f}' for fh, d in harmonics(prog, key)[:12]))
