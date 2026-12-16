#!/usr/bin/env python3
"""XG の音色の差し替えと大きさの補いを決める (第 112 回)。→ local/definitions/xg_voice_swaps.json と xg_voice_levels.json (sc8850_xgdata.py の swaps / levels が読む)

差し替え: results/tone_match.json で、同じプログラム番号の候補が今の音色より 3 以上近いもの。効果音 (PC 113〜128) は外す (物差しが粗く、楽器の違いを取り違える)。
大きさ: MU1000 の大きさ (voice_levels.json、実機) と 8850 の大きさ (エミュ: 差し替えたなら候補の、そうでなければ今の写し方の。エミュと実機の差は中央値 0.03 dB)。
  C3 / C5 の平均。補う量 = −(差 − 全音色の差の中央値) (2 台の出口の大きさの違いは除き、音色どうしの釣り合いだけを合わせる)

    local/venv/bin/python voice_fit.py
"""
import json
import numpy as np

MIN_GAIN = 3.0
SFX_PC = range(113, 129)

lv = json.load(open('results/voice_levels.json'))
tm = json.load(open('results/tone_match.json'))
xg = json.load(open('results/emu_tones_xg.json'))
gs = json.load(open('results/emu_tones_gs.json'))

sw = {}
for k, v in tm.items():
    msb, lsb, prog = (int(x) for x in k.split())
    if msb != 0 or prog in SFX_PC:
        continue
    if v['current'] - v['best'] >= MIN_GAIN:
        sw[f'{lsb} {prog}'] = dict(entry=v['best_entry'], name=v['name'], to=v['best_name'], gain=round(v['current'] - v['best'], 2))

import tone_match as TM
mu_f = TM.hw_feats('mu')
late = lambda fs: any(int(np.argmax(f['env'])) > 30 for f in fs)       # 音の山が 0.3 秒より後 (立ち上がりの遅い音色): 0.15〜0.5 秒の窓では大きさを測れない
diff, skip_late, skip_silent = {}, 0, 0
for k, v in lv.items():
    msb, lsb, prog = (int(x) for x in k.split())
    if msb != 0 or min(v['mu']) < -75:
        continue
    s = sw.get(f'{lsb} {prog}')
    fs = gs[s['entry']]['feat'] if s else xg[k]['feat']
    sc = [f['level'] for f in fs]
    if min(sc) < -90:
        skip_silent += 1
        continue
    if late(fs) or late(mu_f[k]):
        skip_late += 1
        continue
    diff[f'{lsb} {prog}'] = float(np.mean(sc) - np.mean(v['mu']))
off = float(np.median(list(diff.values())))
corr = {k: round(float(np.clip(-(d - off), -12, 12)), 1) for k, d in diff.items()}
json.dump(dict(about='XG の音色の差し替え (第 112 回、local/analysis/xg_calib/voice_fit.py)。"LSB PC(1 始まり)": 表の項目', swaps={k: v['entry'] for k, v in sw.items()},
               detail=sw), open('../../definitions/xg_voice_swaps.json', 'w'), indent=1, ensure_ascii=False)
json.dump(dict(about=f'XG の音色の大きさの補い dB (第 112 回、voice_fit.py)。2 台の差の中央値 {off:+.1f} dB を除いた値', offset=round(off, 2), corrections=corr),
          open('../../definitions/xg_voice_levels.json', 'w'), indent=1, ensure_ascii=False)
a = np.array(list(corr.values()))
print(f'差し替え {len(sw)} 個、大きさを測れた {len(corr)} 個 (立ち上がりが遅く外した {skip_late}、8850 で鳴らない {skip_silent})、2 台の差の中央値 {off:+.1f} dB')
print(f'補う量: |x| >= 1.5 dB が {int((abs(a) >= 1.5).sum())} 個、>= 6 dB が {int((abs(a) >= 6).sum())} 個、範囲 {a.min():+.1f}〜{a.max():+.1f} dB')
for k in sorted(corr, key=lambda k: corr[k])[:12]:
    print('  下げる', k, lv[f'0 {k}']['name'], corr[k])
