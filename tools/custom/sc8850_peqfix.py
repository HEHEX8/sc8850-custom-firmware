#!/usr/bin/env python3
"""バグ #19 の直し (第 71 回): 挿入 EFX のパラメトリック EQ の記録 (Stereo-EQ M1 / M2、それを共有する Spectrum の帯) は、
山を表示の周波数より下に置く (315 Hz が 279 Hz で鳴る、-2.1 半音。250 -> 239、500 -> 478、
630 -> 597、2 kHz -> 1962 Hz)。Q の高い削りはさらに下 (200 Hz Q9 の削りが 179 Hz)。

記録 (0x22c74a + 0x271 x 周波数の段 k (17 段)、125 x 5 バイト = 25 の利得 (-12..+12 dB) x 5 の Q (0.5 / 1 / 2 / 4 / 9))
は [c1, c3, c2, c5, flags] (flags のビット 7 / 6 / 5 / 4: c1 / c3 / c2 / c5 を 1/128 でなく 1/32 で数える)。段の F
(表 0x22c728: バイト / 128、旗 0x80 で x 4。2 sin(pi f / fs) を 8 ビットに切り捨てたもの) を使うと、その部分は
    H(z) = 1 + g (1 - z^-2) / (1 + a1 z^-1 + a2 z^-2),  a2 = 1 + 2 c3 F,  a1 = -(1 + a2) - c2 F,  g = c1 c5 F
(第 45 回。測った山を再現する: 279 Hz、400 Hz での 381 Hz Q9 の削り、200 Hz での 179 Hz)。記録はちょうどの
F 向けに作られていたので、切り捨てた F がどの極も下へ引っぱる。極は a1 / a2、つまり c2 / c3 と F で決まるので、
記録だけで戻せる: このモジュールは F の表をそのままにし (Spectrum の LSP のプログラムも同じ F を持つ)、どの記録の
c2 / c3 / c5 も、表示の周波数での RBJ のピーキング EQ (Q = 表示 / 2、第 45 回で分かったとおり) から作り直す。
両方の目盛りのいちばん近い符号のうち、応答の誤差が最も小さいものを選ぶ (c1 は残すので、その部分の中の大きさは
元のまま)。利得 0 の記録はそのまま。

    local/venv/bin/python tools/custom/sc8850_peqfix.py [--report]     (直しの行、または純正と直した後の誤差の報告)
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402

BASE, FS = 0x200000, 32000
FTAB, SET0, SETLEN = 0x22c728, 0x22c74a, 0x271
NOMINAL = [200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000]
QS = [0.5, 1, 2, 4, 9]
GRID = np.geomspace(30, 15000, 500)
Z = np.exp(-1j * 2 * np.pi * GRID / FS)


def sb(b):
    return b - 256 if b > 127 else b


def F_of(img, k):
    b, fl = img[FTAB - BASE + 2 * k], img[FTAB - BASE + 2 * k + 1]
    return b / 128 * (4 if fl & 0x80 else 1)


def at(k, gi, qi):
    return SET0 - BASE + SETLEN * k + 5 * (5 * gi + qi)


def decode(r, F):
    c1, c3, c2, c5, fl = r
    s = lambda v, bit: sb(v) / (32 if fl & bit else 128)
    C1, C3, C2, C5 = s(c1, 0x80), s(c3, 0x40), s(c2, 0x20), s(c5, 0x10)
    a2 = 1 + 2 * C3 * F
    return -(1 + a2) - C2 * F, a2, C1 * C5 * F


def resp_db(a1, a2, g):
    return 20 * np.log10(np.abs(1 + g * (1 - Z ** 2) / (1 + a1 * Z + a2 * Z ** 2)))


def rbj(f0, Q, dB):
    A, w = 10 ** (dB / 40), 2 * np.pi * f0 / FS
    al = np.sin(w) / (2 * Q)
    a0 = 1 + al / A
    return -2 * np.cos(w) / a0, (1 - al / A) / a0, al * (A - 1 / A) / a0


def codes(x):
    """値 x の候補の (バイト, 目盛りのビットを立てるか): 1/128 と 1/32 のそれぞれで floor / ceil。"""
    out = []
    for big in (False, True):
        sc = 32 if big else 128
        for b in {int(np.floor(x * sc)), int(np.ceil(x * sc))}:
            if -128 <= b <= 127:
                out.append((b, big))
    return out


def regen(r, F, ideal):
    a1i, a2i, gi_ = ideal
    target = resp_db(a1i, a2i, gi_)
    c1, c3, c2, c5, fl = r
    C1 = sb(c1) / (32 if fl & 0x80 else 128)
    best = None
    for b2, big2 in codes((-(1 + a2i) - a1i) / F):
        for b3, big3 in codes((a2i - 1) / (2 * F)):
            C2, C3 = b2 / (32 if big2 else 128), b3 / (32 if big3 else 128)
            a2 = 1 + 2 * C3 * F
            a1 = -(1 + a2) - C2 * F
            if a2 >= 1 or abs(a1) >= 1 + a2:              # 極を単位円の中に保つ
                continue
            for b5, big5 in codes(gi_ / (C1 * F)) if C1 else [(0, False)]:
                g = C1 * (b5 / (32 if big5 else 128)) * F
                err = np.max(np.abs(resp_db(a1, a2, g) - target))
                if best is None or err < best[0]:
                    flags = (fl & 0x80) | (0x40 if big3 else 0) | (0x20 if big2 else 0) | (0x10 if big5 else 0)
                    best = (err, bytes([c1, b3 & 0xff, b2 & 0xff, b5 & 0xff, flags]))
    return best


def fixed_image_patches(img):
    out = []
    for k in range(17):
        F = F_of(img, k)
        blob = bytearray(img[at(k, 0, 0):at(k, 0, 0) + 125 * 5])
        for gi in range(25):
            if gi == 12:
                continue
            for qi in range(5):
                o = 5 * (5 * gi + qi)
                r = bytes(blob[o:o + 5])
                old = np.max(np.abs(resp_db(*decode(r, F)) - resp_db(*rbj(NOMINAL[k], QS[qi] / 2, gi - 12))))
                best = regen(r, F, rbj(NOMINAL[k], QS[qi] / 2, gi - 12))
                if best and best[0] < old:
                    blob[o:o + 5] = best[1]
        out.append((at(k, 0, 0), bytes(blob)))
    return out


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    return [(o, d) for o, d in fixed_image_patches(img) if img[o:o + len(d)] != d]


def report(img):
    new = bytearray(img)
    for o, d in fixed_image_patches(img):
        new[o:o + len(d)] = d
    peak = lambda a: GRID[np.argmax(np.abs(a))]
    for k in range(17):
        F = F_of(img, k)
        rows = []
        for which, im in (('stock', img), ('fixed', new)):
            errs, pk = [], []
            for gi in (0, 6, 18, 24):
                for qi in range(5):
                    o = at(k, gi, qi)
                    d = resp_db(*decode(im[o:o + 5], F))
                    errs.append(np.max(np.abs(d - resp_db(*rbj(NOMINAL[k], QS[qi] / 2, gi - 12)))))
                    pk.append(1200 * np.log2(peak(d) / NOMINAL[k]))
            rows.append(f'{which}: 山 {min(pk):+5.0f}..{max(pk):+4.0f} セント、最大の誤差 {max(errs):4.1f} dB')
        print(f'{NOMINAL[k]:5d} Hz  ' + '  |  '.join(rows))


if __name__ == '__main__':
    img = open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    if '--report' in sys.argv:
        report(img)
    else:
        for o, d in image_patches(img):
            print(f'progpatch {o:x} ' + ' '.join(f'{b:02x}' for b in d))
