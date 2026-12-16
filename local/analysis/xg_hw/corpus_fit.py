#!/usr/bin/env python3
"""束のパートの差 (corpus_parts.py の results/corpus/*.json) から XG モードの CC7 の倍率 (local/definitions/xg_cc7_scale.json) を詰める (第 112 回)。
曲ごとの基準は、その曲のパートの差 (8850 − MU1000) の中央値 (全体の差より、ずれたパートに引っぱられない)。
音色ごとに、基準を引いた差を曲をまたいで中央値にし、2 曲以上で 1.5 dB 以上ずれていれば倍率で打ち消す (±6 dB で止める)。1 曲だけの音色は 2.5 dB 以上のときだけ。
MU1000 のパートが小さすぎるもの (−60 dB 未満)、差が ±15 dB を超えるもの (音色の作りの違い、別の楽器への置き換わり) は使わない。
倍率 = 今の倍率 x 10^(−差 / 40) (CC7 x 倍率が 127 を超える分は効かない。大きくする向きは曲の CC7 しだいで効き残る)。

    local/venv/bin/python local/analysis/xg_hw/corpus_fit.py [--dry] [結果のフォルダー]
"""
import os
import glob
import json
import sys
import numpy as np

R = os.path.abspath(__file__).split('/local/')[0]
TAB = f'{R}/local/definitions/xg_cc7_scale.json'
MIN2, MIN1, MAX_DB, OUTLIER, FLOOR = 1.5, 2.5, 6.0, 15.0, -60.0


def collect(folder):
    want = {}
    for f in sorted(glob.glob(f'{folder}/*.json')):
        d = json.load(open(f))
        rows = [(k, v) for k, v in d['parts'].items() if k != 'all' and v['voice'] and v['mu'] > FLOOR and np.isfinite(v['sc'])]
        diffs = [v['sc'] - v['mu'] for _, v in rows]
        if len(diffs) < 3:
            continue
        base = float(np.median(diffs))
        for k, v in rows:
            x = v['sc'] - v['mu'] - base
            if abs(x) <= OUTLIER:
                want.setdefault(f"{v['voice'][0]} {v['voice'][1]}", []).append(x)
    return want


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '--dry']
    folder = args[0] if args else f'{R}/local/analysis/xg_hw/results/corpus'
    want = collect(folder)
    tab = json.load(open(TAB))
    changed, res = 0, []
    for key, xs in sorted(want.items(), key=lambda kv: [int(x) for x in kv[0].split()]):
        d = float(np.median(xs))
        res.append(d)
        need = MIN2 if len(xs) >= 2 else MIN1
        if abs(d) < need:
            continue
        cur = tab['scale'].get(key, 128)
        new = int(round(min(255, max(1, cur * 10 ** (-float(np.clip(d, -MAX_DB, MAX_DB)) / 40)))))
        if new != cur:
            changed += 1
            if new == 128:
                tab['scale'].pop(key, None)
            else:
                tab['scale'][key] = new
            print(f'{key:7s} 曲 {len(xs)}  差 {d:+5.1f} dB  {cur} → {new}')
    a = np.abs(np.array(res))
    print(f'音色 {len(want)}、|差| 中央 {np.median(a):.2f} dB、1.5 dB 以上 {int(np.sum(a >= 1.5))}、直した {changed}')
    if '--dry' not in sys.argv:
        tab['about'] += f' / 束の曲のパートで詰めた (corpus_fit.py、音色 {len(want)})'
        json.dump(tab, open(TAB, 'w'), indent=1)
