#!/usr/bin/env python3
"""XG の音色の大きさを 2 台で実機で確かめる (第 112 回、CC7 の倍率の表の検算)。各音色で C4 を強さ 100 で 1.6 秒、CC7 100。
大きさは 0.05〜0.35 秒 (短い窓) と 0.05〜1.5 秒 (長い窓) のエネルギー。基準の音色 (最初の 1 つ) との差を 2 台で比べる。

    local/venv/bin/python vol_check.py 名前 "LSB PC [鍵 強さ]" ...      (PC は 0 始まり、最初が基準。鍵・強さの既定は 60 / 100)
"""
import sys
import numpy as np
import dual as D

SLOT = 2.0


def events(voices):
    ev = [(-1.0, bytes.fromhex('b0 5b 00')), (-0.98, bytes.fromhex('b0 5d 00')), (-0.96, bytes.fromhex('b0 5e 00')), (-0.94, bytes.fromhex('b0 0b 7f')),
          (-0.92, bytes.fromhex('b0 0a 40'))]
    for k, v in enumerate(voices):
        lsb, pc, key, vel = (list(v) + [60, 100])[:4]
        t = k * SLOT
        ev += [(t, bytes.fromhex('b0 00 00')), (t + 0.005, bytes([0xb0, 0x20, lsb])), (t + 0.01, bytes([0xc0, pc])), (t + 0.02, bytes.fromhex('b0 07 64')),
               (t + 0.2, bytes([0x90, key, vel])), (t + 1.8, bytes([0x80, key, 0])), (t + 1.85, bytes.fromhex('b0 78 00'))]
    return ev


def level(a, t, w):
    s, e = int((0.42 + t + 0.2 + 0.05) * 32000), int((0.42 + t + 0.2 + w) * 32000)
    return float(10 * np.log10(np.mean(np.sum(a[s:e] ** 2, 1)) + 1e-20))


if __name__ == '__main__':
    name, vs = sys.argv[1], [tuple(int(x) for x in a.split()) for a in sys.argv[2:]]
    r = D.run('volchk_' + name, events(vs), len(vs) * SLOT + 0.5)
    base = {(d, w): level(r[d], 0, w) for d in r for w in (0.35, 1.5)}
    print('音色      短い窓 MU / 8850 / 差    長い窓 MU / 8850 / 差  (基準の音色との差、dB)')
    for k, v in enumerate(vs):
        row = []
        for w in (0.35, 1.5):
            m, s = (level(r[d], k * SLOT, w) - base[(d, w)] for d in ('mu', 'sc'))
            row.append(f'{m:+6.1f} {s:+6.1f} {s - m:+5.1f}')
        print(' '.join(f'{x:3d}' for x in v), '  ', '    '.join(row))
