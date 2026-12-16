#!/usr/bin/env python3
"""ピッチ・エンベロープの模型を正解データ (regcap.py の .npz、音高の目的値 0x1200) と突き合わせる。

    local/venv/bin/python tools/sf2/v2/check_pitch.py <regs ディレクトリ> [--verbose] [--limit N]

対象: 深さ (+18-19) ≠ 0 で、音高の LFO (LFO1 +15、LFO2 +16-17) が 0 の音色。CC1 は 0 (regcap の既定)。
段: L0 → (T1) L1 → (T2) L2 → (T3) L3 → (T4) 0 で保持 / 離鍵で → (T5) L4。すべて直線、時間は 0xa2de
(補正なし、倍率 = キーフォロー (+27 の曲線、+29 / +2a) と ベロシティ (+2c、生のベロシティ))。
レベル = (L − 64) / 63 x 深さ / 1000 半音。音高の基準 (鍵の音高) は実測との差の中央値で合わせる。
差は 1/100 半音 (cent) で数える。
"""
import glob
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_env as F  # noqa: E402
from check_tva import partials_of  # noqa: E402

UNITS = 16384 / 12


def simulate(P, key, vel, hold_t, times, level_div=63):
    D = F.s16(int.from_bytes(P[0x18:0x1a], 'big'))
    L = [(x - 64) / level_div * D / 1000 * UNITS for x in P[0x1b:0x20]]
    T = list(P[0x20:0x25])
    kf = F.keyfollow_factor(F.s8(F.drom()[0x12696e + P[0x27] * 128 + key]), P[0x29])
    kf5 = F.keyfollow_factor(F.s8(F.drom()[0x1269ee + P[0x27] * 128 + key]), P[0x2a])
    vf = F.velocity_factor(vel, P[0x2c])
    fac = [(kf, vf)] * 4 + [(kf5, vf)]
    tgt = [L[1], L[2], L[3], 0.0]
    OFF = 0x8000          # 段の値は u16 なので片寄せて回す

    def seg(i, start, target):
        ms = F.time_ms(T[i], 0, *fac[i]) if T[i] & 0x7f else 0
        return F.Segment(int(round(start)) + OFF, int(round(target)) + OFF, ms, True)
    s = seg(0, L[0], tgt[0])
    st = 0
    out = []
    released = False
    for j, t in enumerate(times):
        if j > 0:
            if not released and t >= hold_t:
                released = True
                s = seg(4, s.out - OFF, L[4])
                st = 4
            elif s.done and st < 3:
                st += 1
                s = seg(st, s.out - OFF, tgt[st])
        o = s.out if (s.done and st >= 3) else s.tick(1)
        out.append(o - OFF)
    return np.array(out, float)


def check_file(path, verbose=False, level_div=63):
    d = np.load(path)
    w, notes, info = d['writes'], d['notes'], json.loads(str(d['info']))
    hdr, parts = partials_of(info)
    res = []
    for pi, P in enumerate(parts):
        if not int.from_bytes(P[0x18:0x1a], 'big') or P[0x15] & 0x7f or int.from_bytes(P[0x16:0x18], 'big'):
            return None
    for i, (key, vel, hold, end) in enumerate(notes):
        sel = (w[:, 5] == i) & (w[:, 2] == 0x1200)
        for vo in sorted(set(map(tuple, w[sel][:, [1, 3]]))):
            n = w[sel & (w[:, 1] == vo[0]) & (w[:, 3] == vo[1])]
            n = n[n[:, 0] < end]
            if len(n) < 10:
                continue
            t, v = n[:, 0], (n[:, 4] & ~1).astype(float)
            best = None
            for pi, P in enumerate(parts):
                if F.tva_velocity(int(vel), P) is None:
                    continue
                m = simulate(P, int(key), int(vel), int(hold), t, level_div)
                off = np.median(v - m)
                e = np.abs(v - m - off) / UNITS * 100
                sc = float(np.percentile(e, 95))
                if best is None or sc < best[0]:
                    best = (sc, pi, e)
            if best:
                res.append((int(key), int(vel), best[0], float(best[2].max())))
                if verbose and best[0] > 5:
                    print(f'   鍵 {key} v {vel} パーシャル {best[1]}: p95 {best[0]:.1f} c 最大 {best[2].max():.1f} c 最初 {int(np.argmax(best[2] > 5))}')
    return info, res


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    verbose = '--verbose' in sys.argv
    lim = next((int(a[8:]) for a in sys.argv if a.startswith('--limit=')), None)
    div = next((float(a[6:]) for a in sys.argv if a.startswith('--div=')), 63)
    files = sorted(glob.glob(os.path.join(args[0], '*.npz'))) if os.path.isdir(args[0]) else args
    n = 0
    allp = []
    for p in files:
        r = check_file(p, verbose, div)
        if not r:
            continue
        info, res = r
        if not res:
            continue
        p95 = [x[2] for x in res]
        allp += p95
        print(f'{os.path.basename(p):22s} {info["name"]:14s} 音 {len(res):3d} 差 p95 の中央 {np.median(p95):6.2f} c 最悪 {max(p95):7.2f} c', flush=True)
        n += 1
        if lim and n >= lim:
            break
    if allp:
        print(f'全体: {n} 音色、音ごとの p95 の中央 {np.median(allp):.2f} c、90 % 点 {np.percentile(allp, 90):.2f} c')


if __name__ == '__main__':
    main()
