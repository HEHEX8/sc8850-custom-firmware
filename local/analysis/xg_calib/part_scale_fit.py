#!/usr/bin/env python3
"""XG モードの CC7 に掛ける音色ごとの倍率を決める (第 112 回、データ ROM で直しきれなかった音色の大きさ)。
→ local/definitions/xg_cc7_scale.json (tools/custom/sc8850_xgvol.py が読む)

残りのずれ = 8850 (エミュ、d0003 の XG の写し方、results/emu_tones_xg_d0003.json) − MU1000 (voice_levels.json) − 全音色の中央値。
立ち上がりの遅い音色 (どちらかで音の山が 0.3 秒より後) は外す。|ずれ| >= 1.5 dB の音色に、倍率 = 128 x 10^(−ずれ / 40) (8850 の Volume は 40·log10(値/127) dB)、
±12 dB で止める。

    local/venv/bin/python part_scale_fit.py
"""
import json
import numpy as np
import tone_match as TM

lv = json.load(open('results/voice_levels.json'))
xg = json.load(open('results/emu_tones_xg_d0003.json'))
mu_f = TM.hw_feats('mu')
late = lambda fs: any(int(np.argmax(f['env'])) > 30 for f in fs)
diff = {}
for k, v in lv.items():
    msb, lsb, prog = (int(x) for x in k.split())
    sc = [f['level'] for f in xg[k]['feat']]
    if msb != 0 or min(v['mu']) < -75 or min(sc) < -90 or late(xg[k]['feat']) or late(mu_f[k]):
        continue
    diff[(lsb, prog - 1)] = float(np.mean(sc) - np.mean(v['mu']))
off = float(np.median(list(diff.values())))
scale = {}
for (lsb, pc), d in diff.items():
    r = float(np.clip(d - off, -12, 12))
    if abs(r) >= 1.5:
        scale[f'{lsb} {pc}'] = max(1, min(255, int(round(128 * 10 ** (-r / 40)))))
json.dump(dict(about=f'XG モードの CC7 の倍率 /128 (第 112 回、part_scale_fit.py)。"LSB PC(0 始まり)"。2 台の差の中央値 {off:+.1f} dB を除いた残り', scale=scale),
          open('../../definitions/xg_cc7_scale.json', 'w'), indent=1)
r = np.array([d - off for d in diff.values()])
print(f'測れた {len(diff)} 音色、残りのずれ |x| 中央 {np.median(abs(r)):.2f} dB、1.5 dB 以上 {len(scale)} 音色 (上げる {sum(1 for v in scale.values() if v > 128)})')
