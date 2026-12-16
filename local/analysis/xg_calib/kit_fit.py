#!/usr/bin/env python3
"""XG のドラム・キットの鍵ごとの差し替えと大きさの補いを決める (第 112 回)。→ local/definitions/xg_drum_fit.json (sc8850_xgdata.py の drums が読む)

XG のキットのレコード (68〜76、XG の行だけが使う) の鍵ごとに:
  差し替え: 8850 のほかのキット (エミュの results/emu_kits_gs.json) で同じ鍵に入っている楽器のうち、MU1000 (results/drum_levels.json) に
    今より 3 以上近いもの → その楽器 (音色レコード) とピッチを写す。距離は tone_match.dist (帯域と時間の形)
  大きさ: 8850 (差し替えたなら候補の、エミュ) − MU1000 から全キット・全鍵の中央値を除いた分を、鍵のレベルの欄 (振幅 ∝ (値/127)²) で補う。±12 dB で止める、1.5 dB 未満はさわらない

    local/venv/bin/python kit_fit.py
"""
import os
import json
import struct
import sys
import numpy as np

sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools/custom')
sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools')
import toolpath  # noqa: E402,F401
import sc8850_xgdata as XD  # noqa: E402
import tone_match as TM  # noqa: E402

DATA = os.path.abspath(__file__).split('/local/')[0] + '/local/builds/xgdata/sc8850_data_d0002.bin'
MIN_GAIN, MIN_DB, MAX_DB = 3.0, 1.5, 12.0

img = open(DATA, 'rb').read()
slot2rec = struct.unpack('>128H', img[XD.KIT_SLOT:XD.KIT_SLOT + 256])
xgrow = img[XD.KIT_ROW + 0x80 * XD.XG_KIT_ROW:XD.KIT_ROW + 0x80 * XD.XG_KIT_ROW + 0x80]
hw = json.load(open('results/drum_levels.json'))
exg = json.load(open('results/emu_kits_xg.json'))
egs = json.load(open('results/emu_kits_gs.json'))


def rec_of(kit):
    return slot2rec[xgrow[int(kit.split()[1])]]


def kit_inst(rec, key):
    base = XD.KIT0 + 0x50c * rec
    return struct.unpack('>H', img[base + 2 * key:base + 2 * key + 2])[0], img[base + 0x100 + 0x80 * 1 + key], img[base + 0x100 + key]


plan, diffs = {}, []
for kit, keys in hw.items():
    rec = rec_of(kit)
    for key, v in keys.items():
        mu, cur = v['mu'], exg[kit]['keys'][key]
        if mu['level'] < -70 or cur['level'] < -70:
            continue
        d0 = TM.dist([mu], [cur])
        best = min(((TM.dist([mu], [g['keys'][key]]), r) for r, g in egs.items() if g['keys'][key]['level'] > -70), default=(99, None))
        entry = dict(kit=kit)
        lv = cur['level']
        if best[1] is not None and d0 - best[0] >= MIN_GAIN and int(best[1]) != rec:
            inst, pitch, level = kit_inst(int(best[1]), int(key))
            entry.update(inst=inst, pitch=pitch, level=level, from_rec=int(best[1]), gain=round(d0 - best[0], 2))
            lv = egs[best[1]]['keys'][key]['level']
        plan[(rec, int(key))] = entry
        diffs.append(((rec, int(key)), lv - mu['level']))
off = float(np.median([d for _, d in diffs]))
out = {}
for (rec, key), d in diffs:
    e = plan[(rec, key)]
    corr = float(np.clip(-(d - off), -MAX_DB, MAX_DB))
    base_level = e.get('level', kit_inst(rec, key)[2])
    if abs(corr) >= MIN_DB:
        e['level'] = max(1, min(127, int(round(base_level * 10 ** (corr / 40)))))
        e['corr'] = round(corr, 1)
    elif 'inst' in e:
        e['level'] = base_level
    if 'inst' in e or 'corr' in e:
        out.setdefault(str(rec), {})[str(key)] = e
json.dump(dict(about=f'XG のキット (レコード 68〜76) の鍵ごとの差し替えと大きさ (第 112 回、kit_fit.py)。2 台の差の中央値 {off:+.1f} dB を除いた。'
                     'inst / pitch / level は書き込む値', offset=round(off, 2), records=out), open('../../definitions/xg_drum_fit.json', 'w'), indent=1)
n_sw = sum(1 for r in out.values() for e in r.values() if 'inst' in e)
n_lv = sum(1 for r in out.values() for e in r.values() if 'corr' in e)
print(f'鍵 {len(diffs)}、差し替え {n_sw}、大きさを補う {n_lv}、2 台の差の中央値 {off:+.1f} dB')
