#!/usr/bin/env python3
"""XG の Reverb の校正の表を、測った値から作る (第 111 回)。→ local/definitions/xg_reverb_calib.json (tools/custom/sc8850_xgrev.py が読む)

入力: results/rev_types.json (XG の 12 種類、MU1000 と 8850 の既定)、results/gs_rev_sweep.json (8850 の GS: Character x Time → RT60 / 大きさ)、
results/mu_rev_time.json (MU1000: P1 → RT60)。
1. 種類ごとに、MU1000 の既定の RT60 になる Time を各 Character で求め、大きさ (Level 64 のとき) が MU1000 にいちばん近い Character を選ぶ
   (純正と同じ Character を 2 dB 分ひいきする: 大きさが 2 dB より大きく近づくときだけ乗り換える)。
2. P1 (0〜69) → MU1000 の RT60: 測った 0〜50 は 4 種類の平均を線で結ぶ。51〜69 は XG の公称の時間の比で伸ばす。
3. Character ごとに P1 → Time: 8850 の Time → RT60 の曲線の逆 (Time 16 より短いのは 0 へ比例、112 で頭打ち = 不具合 #13)。
"""
import argparse
import json
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument('--mu', default='results/rev_types.json', help='MU1000 の目標 (3 回の中央値の results/rev_types_*_r3.json がよい)')
ap.add_argument('--closed', help='今の改造で測った結果 (8850 と MU1000 を同時に)。大きさの倍率を、測った差で直接直す (閉ループ)')
ap.add_argument('--prev', default='../../definitions/xg_reverb_calib.json', help='閉ループで直す元の表')
ap.add_argument('--p1-plate', help='MU1000 の PLATE の P1 → RT60 (rev_p1.py p1 の結果)。Plate の Character の行はこれで作る (MU1000 の PLATE は 2.4 秒ほどで頭打ち)')
ap.add_argument('--mut', help='MU1000 の P1 → RT60 を rev_p1.py p1 の結果 (2 台同時) から読む (既定は results/mu_rev_time.json)')
args = ap.parse_args()

CH = ['Room1', 'Room2', 'Room3', 'Hall1', 'Hall2', 'Plate']
T = [16, 32, 48, 64, 80, 96, 104, 112]
TYPES = {'HALL1': (1, 0), 'HALL2': (1, 1), 'ROOM1': (2, 0), 'ROOM2': (2, 1), 'ROOM3': (2, 2), 'STAGE1': (3, 0), 'STAGE2': (3, 1),
         'PLATE': (4, 0), 'WHITE ROOM': (0x10, 0), 'TUNNEL': (0x11, 0), 'CANYON': (0x12, 0), 'BASEMENT': (0x13, 0)}
STOCK = {'HALL1': 3, 'HALL2': 4, 'ROOM1': 0, 'ROOM2': 1, 'ROOM3': 2, 'STAGE1': 3, 'STAGE2': 3, 'PLATE': 5, 'WHITE ROOM': 0, 'TUNNEL': 5,
         'CANYON': 0, 'BASEMENT': 0}

gs = json.load(open('results/gs_rev_sweep.json'))
mu = json.load(open(args.mu))
if args.mut:   # 2026-10-22: audiorec で録り直した値 (ffmpeg の録音は MU1000 の時間が詰まっていた)
    mut = {k: v['mu'] for k, v in json.load(open(args.mut)).items()}
else:
    mut = json.load(open('results/mu_rev_time.json'))


def curve(c, key):
    return np.array([gs[f'{c} {t}'][key] for t in T])


def time_for(c, rt):
    r = curve(c, 'rt')
    if rt <= r[0]:
        return max(1.0, 16 * rt / r[0])
    if rt >= r[-1]:
        return 112.0
    r = np.maximum.accumulate(r)
    return float(np.interp(rt, r, T))


def level_at(c, t):
    return float(np.interp(t, T, curve(c, 'level')))


def nominal(v):
    if v <= 47:
        return 0.3 + 0.1 * v
    if v <= 57:
        return 5.0 + 0.5 * (v - 47)
    if v <= 67:
        return 10.0 + (v - 57)
    return 25.0 if v == 68 else 30.0


types = {}
for n, (msb, lsb) in TYPES.items():
    rt, lv = mu[n]['mu']['rt'], mu[n]['mu']['level']
    cands = []
    for ci, c in enumerate(CH):
        r = curve(c, 'rt')
        if rt < r[0] * 0.7 or rt > r[-1]:
            continue
        t = time_for(c, rt)
        cands.append((abs(lv - level_at(c, t)) - (2.0 if ci == STOCK[n] else 0.0), ci, t))   # 純正と同じ型を 2 dB 分ひいきする (残響の性格を変えない)
    _, ci, t = min(cands)
    types[n] = dict(msb=msb, lsb=lsb, char=ci, time=int(round(t)), mu_rt=rt, mu_level=lv, sc_level=round(level_at(CH[ci], t), 2),
                    stock_char=STOCK[n])
    types[n]['scale'] = max(1, min(255, round(64 * 10 ** ((lv - types[n]['sc_level']) / 20))))
if args.closed:                      # 閉ループ: 今の倍率で測った 8850 と MU1000 の差で倍率を直す (種類と Time は上で選び直したもの)
    meas = json.load(open(args.closed))
    prev = json.load(open(args.prev))['types']
    for n, d in types.items():
        diff = meas[n]['mu']['level'] - meas[n]['sc']['level']
        old = prev[n].get('scale') or max(1, min(255, round(64 * 10 ** ((prev[n]['mu_level'] - prev[n]['sc_level']) / 20))))
        # Time が変わったら、GS の曲線での大きさの変わり分も足す
        if d['char'] == prev[n]['char']:   # Time も閉ループ: 前の Time で曲線の予想と実測がずれた比の分だけ目標を補正する (2026-10-22)
            pred = float(np.interp(prev[n]['time'], T, np.maximum.accumulate(curve(CH[d['char']], 'rt')))) if prev[n]['time'] >= 16 else \
                curve(CH[d['char']], 'rt')[0] * prev[n]['time'] / 16
            d['time'] = int(round(time_for(CH[d['char']], d['mu_rt'] * pred / meas[n]['sc']['rt'])))
            d['sc_level'] = round(level_at(CH[d['char']], d['time']), 2)
        dt = level_at(CH[d['char']], d['time']) - level_at(CH[prev[n]['char']], prev[n]['time'])
        d['scale'] = max(1, min(255, round(old * 10 ** ((diff - dt) / 20))))

vals = sorted({int(k.split()[-1]) for k in mut})
mean = [float(np.mean([mut[k]['rt'] for k in mut if int(k.split()[-1]) == v])) for v in vals]
p1 = []
for v in range(70):
    if v <= vals[-1]:
        p1.append(float(np.interp(v, vals, mean)))
    else:
        p1.append(mean[-1] * nominal(v) / nominal(vals[-1]))
table = [[int(round(min(127, time_for(c, p1[v])))) for v in range(70)] for c in CH]
if args.p1_plate:
    pm = json.load(open(args.p1_plate))
    pv = sorted(int(k.split()[-1]) for k in pm if k.startswith('PLATE'))
    prt = [pm[f'PLATE {v}']['mu']['rt'] for v in pv]
    plate = [float(np.interp(v, pv, prt)) if v <= pv[-1] else prt[-1] for v in range(70)]   # 50 より上は頭打ちのまま
    table[CH.index('Plate')] = [int(round(min(127, time_for('Plate', plate[v])))) for v in range(70)]
out = dict(about='XG の Reverb の校正 (第 111 回、local/analysis/xg_calib/rev_fit.py が作る)。types: XG の種類 → GS の Character / Time、'
                 'p1_rt: MU1000 の P1 → RT60 (秒)、p1_time: Character (0 Room1 .. 5 Plate) ごとの P1 → GS の Time。',
           types=types, p1_rt=[round(x, 3) for x in p1], p1_time=table)
json.dump(out, open('../../definitions/xg_reverb_calib.json', 'w'), indent=1, ensure_ascii=False)
for n, d in types.items():
    print(f"{n:11s} → {CH[d['char']]:5s} Time {d['time']:3d}  (純正 {CH[d['stock_char']]})  RT60 の目標 {d['mu_rt']:.2f}  倍率 {d['scale']}")
print('P1 → RT60', [round(x, 2) for x in p1[::10]])
for c, row in zip(CH, table):
    print(c, row[::5])
