#!/usr/bin/env python3
"""TVF の模型 (fw_env) を正解データ (regcap.py の .npz) の TVF-F の目的値 (XP 0x1300) と突き合わせる。

    local/venv/bin/python tools/sf2/v2/check_tvf.py <regs ディレクトリ or .npz ...> [--verbose]

段: 始め 0 (バイアスからの相対) → +3a (T1 = +3f) → +3b (T2) → +3c (T3) → +3d (T4、保持) / 離鍵で → +3e (T5 = +43)。形はすべて直線。
カットオフの値 c = (+2f << 8) + キー・バイアス + 段の出力 (LFO はまだ入れない)。目的値 = tvf_cutoff_reg(c, +30)。
"""
import glob
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_env as F  # noqa: E402
from check_tva import partials_of  # noqa: E402


def simulate(P, key, vel, hold_t, times):
    tv = F.tvf_velocity(vel, P)
    bias = F.tvf_keybias(P, key)
    base = min((P[0x2f] << 8) + bias, 0x7fff)
    base += int(os.environ.get('TVF_CUT_OFF', '0'))          # パートのカットオフの補正 (1/256 単位)
    fac, flag = F.tvf_depth_factor(P, tv)
    lv = [F.tvf_level(P, P[0x3a + k], fac, flag) for k in range(5)]
    kf = F.keyfollow_factor(F.s8(F.drom()[0x127bee + P[0x46] * 128 + key]), P[0x48])
    kf5 = F.keyfollow_factor(F.s8(F.drom()[0x127eee + P[0x47] * 128 + key]), P[0x49])
    v1, v2 = F.velocity_factor(tv, P[0x4b]), F.velocity_factor(tv, P[0x4c])
    fac_t = [(kf, v1), (kf, v1), (kf, v2), (kf, v2), (kf5, v2)]
    T = list(P[0x3f:0x44])
    res = min(max(P[0x30] + int(os.environ.get('TVF_RES_OFF', '0')), 0), 127)

    def seg(st, start):
        return F.Segment(start & 0xffff, lv[st] & 0xffff, F.tvf_time_ms(T[st], 0, *fac_t[st]), True)
    s = seg(0, 0)
    st = 0
    out = []
    released = False
    for j, t in enumerate(times):
        if j > 0:
            if not released and t >= hold_t:
                released = True
                s = seg(4, s.out)
                st = 4
            elif s.done and st < 3:
                st += 1
                s = seg(st, s.out)
        o = s.out if (s.done and (st == 3 or st == 4)) else s.tick(1)
        c = base + F.s16(o)
        out.append(F.tvf_cutoff_reg(c, res))
    return np.array(out)


def check_file(path, verbose=False):
    d = np.load(path)
    w, notes, info = d['writes'], d['notes'], json.loads(str(d['info']))
    hdr, parts = partials_of(info)
    tot = bad = worst = 0
    for i, (key, vel, hold, end) in enumerate(notes):
        sel = (w[:, 5] == i) & (w[:, 2] == 0x1300)
        for vo in sorted(set(map(tuple, w[sel][:, [1, 3]]))):
            n = w[sel & (w[:, 1] == vo[0]) & (w[:, 3] == vo[1])]
            n = n[n[:, 0] < end]
            if len(n) < 5:
                continue
            t = n[:, 0]
            v = (n[:, 4] & ~1).astype(np.int64)
            best = None
            for pi, P in enumerate(parts):
                if F.tva_velocity(int(vel), P) is None:
                    continue
                m = simulate(P, int(key), int(vel), int(hold), t)
                e = np.abs(v - m)
                sc = (int((e > 2).sum()), int(e.max()))
                if best is None or sc < best[0]:
                    best = (sc, pi, e, m)
            if best is None:
                continue
            (b, wst), pi, e, m = best
            tot += len(e)
            bad += b
            worst = max(worst, wst)
            if verbose and b:
                j = int(np.argmax(e > 2))
                print(f'  鍵 {key} v {vel} ボイス {vo} パーシャル {pi}: 差>2 {b}/{len(e)} 最大 {wst} 最初 {j} 実測 {v[j]:#x} 模型 {m[j]:#x}')
    return info, tot, bad, worst


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    files = []
    for a in args:
        files += sorted(glob.glob(os.path.join(a, '*.npz'))) if os.path.isdir(a) else [a]
    T = B = 0
    for p in files:
        info, tot, bad, worst = check_file(p, '--verbose' in sys.argv)
        T += tot
        B += bad
        print(f'{os.path.basename(p):24s} {info["name"]:14s} 刻み {tot:6d} 差>2 {bad:6d} 最大 {worst}', flush=True)
    print(f'全体: {T} 刻み中 {T - B} が差 2 以内 ({100 * (T - B) / max(T, 1):.2f} %)')


if __name__ == '__main__':
    main()
