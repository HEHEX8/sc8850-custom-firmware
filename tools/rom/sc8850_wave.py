#!/usr/bin/env python3
"""SC-8850 の波形 ROM: スクランブルを解いた像 (local/rom/stock/sc8850_wave.bin。XP のダンプの並びの 2 つの
チップ R01891445 + R01891456 を gearmulator の decodeXpWaveDump に通したもの) と FCE-DPCM の復号器。

サンプルの表の項 (tools/rom/sc8850_rom.py の Rom.sample): b0 = チップの選択 << 4 | バンク、その後に 3 バイトの
番地。ループと終わりも同じ (番地は同じチップ / バンクの中)。1 MiB のバンクはそれぞれ
自分の指数の表を持つ: (addr & ~0x3f) >> 5 の 16 ビットの語が 4 ビットの指数を 4 つ持ち、
16 バイトに 1 つ (ニブル (addr >> 4) & 3)。1 バイトは符号つきの仮数。差分 = 仮数 << 指数
(指数 11-15: 0)。18 ビットで一巡りするアキュムレーターに足していく。
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_rom import Rom  # noqa: E402

WAVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'local', 'rom', 'stock', 'sc8850_wave.bin')
_img = None


def image():
    global _img
    if _img is None:
        _img = np.fromfile(WAVE, np.uint8)
    return _img


def bank_base(b0):
    return ((b0 >> 4) & 7) * 0x400000 + (b0 & 0x0F) * 0x100000


def decode(b0, start, end):
    """番地 start..end (end を含む) のアキュムレーターの値 (整数、18 ビットの符号つき)。"""
    img = image()
    base = bank_base(b0)
    a = np.arange(start, end + 1, dtype=np.int64) & 0xFFFFF
    m = img[base + a].view(np.int8).astype(np.int64)
    w = (a & ~0x3F) >> 5
    ex = img[base + w].astype(np.int64) | (img[base + w + 1].astype(np.int64) << 8)
    e = (ex >> (((a >> 4) & 3) * 4)) & 0xF
    d = np.where(e <= 10, m << np.minimum(e, 10), 0)
    acc = np.cumsum(d) & 0x3FFFF
    return np.where(acc >= 0x20000, acc - 0x40000, acc)


def sample(rom, n):
    """ROM のサンプル n を浮動小数 (-1..1) で、そのループの始めの番号とともに。サンプルの表を通す。"""
    s = rom.sample(n)
    raw = rom.d[rom.samples_at + n * 22]
    x = decode(raw, s['start'] & 0xFFFFFF, s['end'] & 0xFFFFFF)
    return x / 131072.0, (s['loop'] - s['start']) & 0xFFFFFF, s


def deltas(b0, start, end):
    """番地 start..end の番地ごとの差分 (整数)。"""
    acc = decode(b0, start, end)
    return np.diff(np.r_[0, acc])


def loop_points(rom, n):
    """サンプル n の (mode, L, E): ループのモード (レコードのバイト 10)、サンプルの始めからの
    ループの始めと終わり。"""
    s = rom.sample(n)
    return (rom.d[rom.samples_at + n * 22 + 10], (s['loop'] - s['start']) & 0xffffff,
            (s['end'] - s['start']) & 0xffffff)


def loops(rom, n):
    """音が鳴る間、XP がサンプル n を鳴らし続けるか: 0 < L < E の前向きのループ (モード 0)、
    または往復のループ (モード 1、0 <= L < E。L = 0 はサンプル全体を往復する) ならどれでも。"""
    mode, L, E = loop_points(rom, n)
    return (mode == 0 and 0 < L < E) or (mode == 1 and 0 <= L < E)


def playable(rom, n):
    """XP が鳴らすとおりのサンプルを、前向きにしかループしない再生器用に: (データの浮動小数, ループ
    (始め, 終わり) か None)。ループのモード (レコードのバイト 10): 0 前向きのループ、1 往復、2 1 回きり、
    6 逆向きの 1 回きり (終わりから始めへ向かって読む)。

    往復 (xpLib の advanceVoiceAddress): ボイスはサンプルの始めから E まで進む。ループの
    境目では動かずに向きを変えるので、境目の番地は 2 回読まれる: 0..E、
    次に E..L、L..E、E..L、... DPCM のアキュムレーター (18 ビット、一巡り) は、番地がどちらへ進んでも読んだ差分を
    すべて足すので、後ろ向きの回は前向きの回を鏡に映して符号を変えたものになる。
    ROM の往復のサンプルはどれも L..E の差分の和が 0 (acc[E] == acc[L-1]) なので、
    E..L の後、アキュムレーターは最初の回で L の前にあった所に立つ: 読みの並びは
    L から先は L..E、E..L をちょうど繰り返し、データ 0..E、E..L は [L, end) で継ぎ目なくループする
    (和が 0 でなければ、ループの上に坂として広がる)。L = 0、つまりループの始めがサンプルの
    始めなら、サンプル全体を往復する: 1 回きりではない。"""
    rec = rom.d[rom.samples_at + n * 22:rom.samples_at + n * 22 + 22]
    s = rom.sample(n)
    b0, mode = rec[0], rec[10]
    st, lp, en = s['start'] & 0xffffff, s['loop'] & 0xffffff, s['end'] & 0xffffff
    if mode == 6:
        dl = deltas(b0, st, en)
        y = np.cumsum(dl[::-1])
        return y / 131072.0, None
    acc = decode(b0, st, en)
    L, E = lp - st, en - st
    if mode == 1 and 0 <= L < E:
        dl = np.diff(np.r_[0, acc]).astype(np.int64)
        y = np.cumsum(dl[np.r_[np.arange(0, E + 1), np.arange(E, L - 1, -1)]])
        drift = int(y[-1] - (y[L - 1] if L else 0))   # 後ろ向きの回の終わりと、L の前の値の差
        y = (((y + 0x20000) & 0x3FFFF) - 0x20000).astype(float)
        if drift % 0x40000:
            y[L:] -= drift * np.arange(1, len(y) - L + 1) / (len(y) - L)
        ls = L
        if ls < 8:          # SoundFont のループはサンプルの 8 点目から始まる: 回して、同じ並びに
            y = np.r_[y, y[ls:8]]
            ls = 8
        return y / 131072.0, (ls, len(y))
    x = acc / 131072.0
    if mode == 0 and 0 < L < E:
        return x, (L, E + 1)
    return x, None
