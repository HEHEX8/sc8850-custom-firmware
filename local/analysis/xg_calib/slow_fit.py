#!/usr/bin/env python3
"""立ち上がりの遅い音色の CC7 の倍率を、長い音の測定で決めて local/definitions/xg_cc7_scale.json に足す (第 112 回)。
MU1000 = results/slow_levels.json、8850 = エミュ (slow_levels.emu_levels、Build 0130 + d0003、遅い音色は表に無いので倍率なし)。
2 台の差の中央値を除いた残りが 1.5 dB 以上なら、倍率 = 128 x 10^(−残り / 40)、±12 dB で止める。

    local/venv/bin/python slow_fit.py
"""
import os
import json
import numpy as np
import slow_levels as S

R = os.path.abspath(__file__).split('/local/')[0]
mu = json.load(open(S.PATH))
sc = S.emu_levels(f'{R}/local/builds/build130/R01678145_custom_b0130.bin', f'{R}/local/builds/xgdata/sc8850_data_d0003.bin')
json.dump(sc, open('results/slow_levels_emu.json', 'w'), indent=1)
diff = {k: sc[k] - v['mu'] for k, v in mu.items() if k in sc and v['mu'] > -75 and sc[k] > -90}
off = float(np.median(list(diff.values())))
tab = json.load(open('../../definitions/xg_cc7_scale.json'))
added = 0
for k, d in diff.items():
    msb, lsb, prog = (int(x) for x in k.split())
    r = float(np.clip(d - off, -12, 12))
    key = f'{lsb} {prog - 1}'
    if abs(r) >= 1.5 and key not in tab['scale']:
        tab['scale'][key] = max(1, min(255, int(round(128 * 10 ** (-r / 40)))))
        added += 1
tab['about'] += f' / 立ち上がりの遅い音色は slow_fit.py (長い音、差の中央値 {off:+.1f} dB)'
json.dump(tab, open('../../definitions/xg_cc7_scale.json', 'w'), indent=1)
a = np.array([d - off for d in diff.values()])
print(f'遅い音色 {len(diff)}、残りのずれ |x| 中央 {np.median(abs(a)):.2f} dB、表に足した {added}、表の全部 {len(tab["scale"])}')
