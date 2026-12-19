#!/usr/bin/env python3
"""液晶ビットマップの差分の符号を変えたら何バイトになるかの試算 (Bad Apple 30 fps 全体)。

案:
  base     今の符号 (sc8850_bitmapfx.frame_messages と同じ考え方、ビット数で数える)
  vmove    参照に「本体の前の行 y-1 / y+1 / y-2 / y+2 のずらし」を足す (種類を 3 ビットに)
  lossyL   本体の今の行と、境目の数が同じで全部のずれが L ドット以内なら送らない (誤差は L ドットまでで溜まらない)
  budgetB  1 コマ B バイトまで。超える分は誤差の大きい行から送り、残りは次のコマへ回す (間引きの代わり)
CPU は USB の受信 29 µs / バイト (第 63 回の 86 µs / パケット) と、復号は送った行の数に比例 (第 64 回の 4.7 ms を重い場面の行数で割った値) で見積もる。

    <動画側の venv>/bin/python local/analysis/bitmap_compress/variants.py
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / 'tools' / 'custom'))
import sc8850_bitmapfx as FX  # noqa: E402

W, H = 160, 64
US_PER_BYTE = 86.0 / 3


def trans(row):
    d = np.flatnonzero(np.diff(np.r_[0, row.astype(np.int8)]))
    return d.tolist()


def gam(n):
    return 2 * (n.bit_length() - 1) + 1


def sgn(d):
    return gam(abs(d) + 1) + (1 if d else 0)


def absolute_bits(t):
    b, last = gam(len(t) + 1), -1
    for p in t:
        b += gam(p - last); last = p
    return b


def moved_bits(t, ref):
    return sum(sgn(p - q) for p, q in zip(t, ref))


def count_bits(t, pt):
    b, last = sgn(len(t) - len(pt)), -1
    for k, p in enumerate(t):
        b += sgn(p - pt[k]) if k < len(pt) else gam(p - last)
        last = p
    return b


def row_bits(t, P, y, above, vmove):
    """変わった行 1 本の費用 (先頭の 1 ビット + 種類 + 中身)。"""
    c = [absolute_bits(t)]
    refs = [P[y], above] + ([P[y + d] if 0 <= y + d < H else None for d in (-1, 1, -2, 2)] if vmove else [])
    for r in refs:
        if r is not None and len(r) == len(t):
            c.append(moved_bits(t, r))
    if len(P[y]) != len(t):
        c.append(count_bits(t, P[y]))
    return 1 + (3 if vmove else 2) + min(c)


def close(t, p, L):
    return len(t) == len(p) and all(abs(a - b) <= L for a, b in zip(t, p))


def run(imgs, vmove=False, L=0, budget=None):
    mod = imgs[0].copy()                       # 本体の液晶の中身 (最初のコマは届いている前提)
    sizes, rows_sent, err = [], [], []
    for im in imgs[1:]:
        T = [trans(im[y]) for y in range(H)]
        P = [trans(mod[y]) for y in range(H)]
        cand = []                                # (誤差のドット数, y)
        for y in range(H):
            if T[y] == P[y] or (L and close(T[y], P[y], L)):
                continue
            cand.append((int((im[y] != mod[y]).sum()), y))
        if budget is not None:
            cand.sort(reverse=True)
        chosen, bits = set(), 0
        for e, y in cand:
            # 上の行の参照は本体に届いた行なら新しい、届かなかったら古い (近似: 送る行だけ新しい)
            above = (T[y - 1] if (y - 1) in chosen else P[y - 1]) if y else None
            b = row_bits(T[y], P, y, above, vmove)
            if budget is not None and (bits + b + 7) // 7 + 10 > budget:
                continue
            chosen.add(y); bits += b
        bits += (max(chosen) + 1 - min(chosen) - len(chosen)) if chosen else 0   # 間の変わらない行 1 ビットずつ
        nbytes = -(-bits // 7)
        msgs = max(1, -(-nbytes // 120))
        sizes.append(nbytes + 10 * msgs)
        rows_sent.append(len(chosen))
        for y in chosen:
            mod[y] = im[y]
        err.append(int((mod != im).sum()))
    return np.array(sizes), np.array(rows_sent), np.array(err)


def report(name, s, r, e, dec_us_per_row):
    sec = np.convolve(s, np.ones(30), 'valid')
    cpu = (s * US_PER_BYTE + r * dec_us_per_row) * 30 / 1e6     # 30 fps での CPU の割合
    cpu_sec = np.convolve(cpu, np.ones(30) / 30, 'valid')
    print(f'{name:10s} 平均 {s.mean():6.1f} B  上位1% {np.percentile(s, 99):5.0f} B  1秒窓最大 {sec.max():6.0f} B/s  '
          f'CPU 平均 {cpu.mean()*100:4.1f}% 1秒窓最大 {cpu_sec.max()*100:4.1f}%  '
          f'誤差ドット 平均 {e.mean():5.1f} 最大 {e.max()}')


if __name__ == '__main__':
    imgs = np.load(HERE / 'work' / 'badapple_lcd.npy')
    s, r, e = run(imgs)
    # 復号の 4.7 ms は重い場面 (送る行の多い所) の値: 上位 1 % のコマの行数で割る
    dec = 4700.0 / np.percentile(r, 99)
    print(f'復号の見積もり {dec:.0f} µs / 行 (上位1%のコマ {np.percentile(r, 99):.0f} 行)')
    report('base', s, r, e, dec)
    report('vmove', *run(imgs, vmove=True), dec)
    for L in (1, 2):
        report(f'lossy{L}', *run(imgs, L=L), dec)
    report('vmove+L1', *run(imgs, vmove=True, L=1), dec)
    for B in (60, 90):
        report(f'budget{B}', *run(imgs, budget=B), dec)
        report(f'L1+bud{B}', *run(imgs, vmove=True, L=1, budget=B), dec)


def decimate_report(imgs, k, dec):
    """比べる相手: k コマに 1 コマだけ送る (今の間引き)。誤差は間引いたコマの見た目との差。"""
    s, r, _ = run(imgs[::k])
    per_sec = np.convolve(s, np.ones(30 // k), 'valid')
    cpu = (s * US_PER_BYTE + r * dec) * (30 / k) / 1e6
    e = [int((imgs[i - i % k] != imgs[i]).sum()) for i in range(1, len(imgs))]
    print(f'間引き1/{k}  平均 {s.mean():6.1f} B/送るコマ  1秒窓最大 {per_sec.max():6.0f} B/s  '
          f'CPU 平均 {cpu.mean()*100:4.1f}% 1秒窓最大 {np.convolve(cpu, np.ones(30//k)/(30//k), "valid").max()*100:4.1f}%  '
          f'誤差ドット 平均 {np.mean(e):5.1f} 最大 {max(e)}')
