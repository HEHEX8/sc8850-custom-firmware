#!/usr/bin/env python3
"""XG の Chorus の校正の表を、測った値から作る (第 112 回)。→ local/definitions/xg_chorus_calib.json (tools/custom/sc8850_xgcho.py が読む)

物差しは cho_meas: いちばん短い遅れ d_min (ms)、LFO (Hz)、揺れの深さ (山から谷、ms)、Feedback の比、大きさ (dB)。
8850 の GS (results/gs_cho_sweep.json): 遅れは Delay の値から上へだけ揺れる。d_min は Delay の曲線 (0 → 0 ms、127 → 23.8 ms)、
  揺れは Depth に比例 (約 0.257 ms / 段)、LFO は Rate に比例 (約 0.122 Hz / 段、32 より上は測れないので比例で延ばす)
MU1000 (CHORUS1 の掃引 results/cho_params_mu.json): LFO = 資料の table#1 (P1)、揺れ = 係数 x P2、d_min = 係数 + 資料の table#2 (P4)。
  系統 (0 Chorus / 1 Celeste / 2 Flanger / 3 その他) ごとに係数を測った点から決める (Celeste・Symphonic は results/cho_params2_mu.json、
  Flanger は入力をステレオで扱うので Dry Level 0 で測った results/cho_params2_flanger_d0.json)
入力をステレオで扱う種類 (CHORUS4 / CELESTE4 / FLANGER1〜3 / ENS DETUNE) はシステムでは測れず、Insertion 1 (cho_ins.py) で測った
  results/cho_ins_mu.json / results/cho_ins_flanger_mu.json を使う。Insertion の遅れはシステムより約 6.1 ms 短い (CHORUS1 / CHORUS2 で 6.06)、
  大きさはシステムより約 6.5 dB 大きく出る (Chorus / Celeste の測れた種類の中央値) ので、その分を足してシステムの値に読み替える。
  Flanger 系: d_min = 6.7 + table#2 (Chorus 系と同じ)、揺れ 0.076 ms / P2、LFO = table#1。8850 の GS の Flanger の型も Delay の目盛りは Chorus と同じ
  (127 で 23.7 ms、2026-10-22 に測った) なので、0130 から Delay を 127 のままにせず Chorus と同じ式で引く (0129 までは遅れが約 24 ms と長すぎた)
Feedback: 物差しが粗い (0 でも 0.06〜0.13 出る) ので、表は |P3 − 64| x 2.6 (120 で止める、発振させない)、種類の既定は測った比の 0 からの増え分を GS の曲線で逆に引く。
種類ごとの目標は 14 種類の MU1000 の測定 (Dry Level 0 で測った results/cho_types_mu_d0.json があればそれ)。

    local/venv/bin/python cho_fit.py [--types results/cho_types_b0113.json] [--closed results/cho_types_b0114.json --prev 前の表]
"""
import argparse
import json
import os
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument('--types', default='results/cho_types_b0113.json')
ap.add_argument('--d0', default='results/cho_types_mu_d0.json')
ap.add_argument('--closed', help='今の改造で測った 14 種類 (MU1000 と 8850)。大きさの倍率を、測った差で直す (閉ループ)')
ap.add_argument('--prev', default='../../definitions/xg_chorus_calib.json')
ap.add_argument('--fresh', default='', help='閉ループにしない種類 (カンマ区切り。中身を変えたので前の倍率と測った差が当てにならない)')
args = ap.parse_args()

ORDER = ['CHORUS1', 'CHORUS2', 'CHORUS3', 'CHORUS4', 'CELESTE1', 'CELESTE2', 'CELESTE3', 'CELESTE4', 'FLANGER1', 'FLANGER2', 'FLANGER3',
         'SYMPHONIC', 'PHASER1', 'ENS DETUNE']
FAM = {n: 0 if n.startswith('CHORUS') else 1 if n.startswith('CELESTE') else 2 if n.startswith('FLANGER') else 3 for n in ORDER}
XT = json.load(open('../../definitions/xg_effect_tables.json'))
T1, T2 = np.array(XT['lfo_hz']), np.array(XT['delay_offset_ms'])
FB_MU0, FB_GS0 = 0.13, 0.057          # Feedback の物差しの、Feedback 0 のときの値 (MU1000 の CHORUS1 P3 = 64、8850 の GS Feedback 0)

gs = json.load(open('results/gs_cho_sweep.json'))
ty = json.load(open(args.types))
d0 = json.load(open(args.d0)) if os.path.exists(args.d0) else {}
p0 = json.load(open('results/cho_params_mu.json'))
p2 = json.load(open('results/cho_params2_mu.json')) if os.path.exists('results/cho_params2_mu.json') else {}
pf = json.load(open('results/cho_params2_flanger_d0.json')) if os.path.exists('results/cho_params2_flanger_d0.json') else {}
ins = json.load(open('results/cho_ins_mu.json'))
insf = json.load(open('results/cho_ins_flanger_mu.json'))
# Insertion → システムの読み替え: 遅れ (山から谷の下側) の差と大きさの差
INS_DLY = float(np.median([(ty[n]['mu']['delay_ms'] - ty[n]['mu']['depth_ms'] / 2) - (ins[n]['delay_ms'] - ins[n]['depth_ms'] / 2) for n in ('CHORUS1', 'CHORUS2')]))
INS_LV = float(np.median([ty[n]['mu']['level_db'] - ins[n]['level_db'] for n in ins if ty[n]['mu']['level_db'] > -40 and n[:6] in ('CHORUS', 'CELEST')]))


def gs_pts(what, key):
    pts = sorted((int(k.split('=')[1]), v[key]) for k, v in gs.items() if k.startswith(what + '='))
    return np.array([p[0] for p in pts], float), np.array([p[1] for p in pts], float)


def prop(what, key, hi):
    x, y = gs_pts(what, key)
    k = (x > 0) & (x <= hi)
    return float(np.sum(x[k] * y[k]) / np.sum(x[k] ** 2))


RATE_HZ, DEPTH_MS = prop('rate', 'lfo_hz', 32), prop('depth', 'depth_ms', 127)


def gs_rate(hz):
    return int(np.clip(round(hz / RATE_HZ), 0, 127))


def gs_depth(ms):
    return int(np.clip(round(ms / DEPTH_MS), 0, 127))


def gs_delay(ms):
    x, y = gs_pts('delay', 'd_min')
    return int(round(float(np.clip(np.interp(ms, np.maximum.accumulate(y), x), 0, 127))))


def gs_fb(excess):
    x, y = gs_pts('fb', 'fb')
    y = np.maximum.accumulate(y - FB_GS0)
    return int(min(120, round(float(np.interp(max(0.0, excess), y, x)))))


def fam_points(fam):
    """系統 fam の MU1000 の掃引: {番地: [(値, 測定)]}"""
    if fam == 0:
        src = {k: v['mu'] for k, v in p0.items()}
    elif fam == 2:
        src = {k.split(' ', 1)[1]: v['mu'] for k, v in pf.items()}
    else:
        n = 'CELESTE1' if fam == 1 else 'SYMPHONIC'
        src = {k.split(' ', 1)[1]: v['mu'] for k, v in p2.items() if k.startswith(n + ' ')}
    out = {}
    for k, m in src.items():
        lo, v = k.split('=')
        out.setdefault(int(lo, 16), []).append((int(v), m))
    return out


def coef(fam):
    """系統の係数: LFO の倍率 (table#1 に対して)、揺れの ms / P2、d_min − table#2 (ms)"""
    pts = fam_points(fam)
    dly = 0x24 if fam == 3 else 0x25
    a0, b0, c0 = coef(0) if fam else (1.0, 0.148, 6.7)
    if not pts.get(dly):
        return a0, b0, c0
    a = [m['lfo_hz'] / T1[v] for v, m in pts.get(0x22, []) if v > 0 and m['depth_ms'] > 0.5 and m['lfo_hz'] < 4.5]
    b = [m['depth_ms'] / v for v, m in pts.get(0x23, []) if v > 0 and m['fit_rms_ms'] < 2]
    c = [m['d_min'] - T2[v] for v, m in pts[dly] if m['d_min'] > 0.3 and m['fit_rms_ms'] < 2]
    return (float(np.median(a)) if a else a0, float(np.median(b)) if b else b0, float(np.median(c)) if c else c0)


COEF = [coef(f) for f in range(4)]
# Flanger 系は Insertion の FLANGER1 の掃引 (Feedback 0) から: d_min − table#2 (+ システムとの差)、揺れ / P2 (P4 を動かした 4 点と P2 の 2 点)
_c = [insf[k]['delay_ms'] - insf[k]['depth_ms'] / 2 - T2[int(k.split('=')[1])] + INS_DLY for k in insf if k.startswith('P4=') and k != 'P4=0']
_b = [insf[k]['depth_ms'] / int(k.split('=')[1]) for k in insf if k.startswith('P2=')]
COEF[2] = (1.0, float(np.median(_b)), float(np.median(_c)))
COEF[1] = (1.0,) + COEF[1][1:]   # Celeste は 3 相の LFO: 遅れの山が 3 つの声を渡り歩いて見かけの速さが 3 倍に出る。資料の意味 (P1 = LFO の速さ) のまま

# XG の仕様の種類ごとの既定 (P1 LFO, P2 Depth, P3 Feedback, P4 Delay Offset)。測れた種類で確かめた: CHORUS1 (6, 54, -, 106)、
# CHORUS2 (8, 63, -, 30) の LFO・揺れ・d_min は測った値と 1 % 以内、CELESTE1 / CELESTE2 の LFO 0.51 / 1.18 Hz も一致
XG_DEF = {'CHORUS1': (6, 54, 77, 106), 'CHORUS2': (8, 63, 64, 30), 'CHORUS3': (4, 44, 64, 110), 'CHORUS4': (9, 32, 69, 104),
          'CELESTE1': (12, 32, 64, 0), 'CELESTE2': (28, 18, 90, 2), 'CELESTE3': (4, 63, 44, 2), 'CELESTE4': (8, 29, 64, 0),
          'FLANGER1': (14, 14, 104, 2), 'FLANGER2': (32, 17, 26, 2), 'FLANGER3': (4, 109, 109, 2)}
# Flanger 系は GS の Flanger の型 (Macro 5) を選び、Delay / Rate / Depth は Chorus 系と同じ式 (係数は Insertion の掃引)。Feedback は |P3 − 64| x 2.8 (既定の P3 104 で 112)
FL_FB_PER = 2.8


def fb_lut(fam, v):
    if fam == 3:        # その他 (SYMPHONIC は P3 が Delay Offset、PHASER / ENS DETUNE は別の意味): P3 で Feedback を動かさない
        return 0
    return min(120, round((FL_FB_PER if fam == 2 else 2.6) * abs(v - 64)))


types = {}
lv64 = float(np.interp(64, *gs_pts('level', 'level_db')))
for n in ORDER:
    fam = FAM[n]
    a, b, c = COEF[fam]
    m = ty[n]['mu']
    if n in XG_DEF:
        p1, p2_, p3, p4 = XG_DEF[n]
        src = '既定'
        if fam == 2:
            d = dict(delay=gs_delay(c + T2[p4]), rate=gs_rate(a * T1[p1]), depth=gs_depth(b * p2_), fb=fb_lut(2, p3))
        else:
            d = dict(delay=gs_delay(c + T2[p4]), rate=gs_rate(a * T1[p1]), depth=gs_depth(b * p2_), fb=min(48, fb_lut(fam, p3)))
    elif m['level_db'] > -40 and m['fit_rms_ms'] < 2.5:    # SYMPHONIC / PHASER1: 測った値
        src = '測'
        d = dict(delay=gs_delay(m['d_min']), rate=gs_rate(m['lfo_hz']), depth=gs_depth(m['depth_ms']), fb=min(48, gs_fb(m['fb'] - FB_MU0)))
    else:                                                  # ENS DETUNE: Detune を Chorus の揺れで近づける (Insertion で測った遅れ・速さ・揺れ)
        src = '挿'
        mi = ins[n]
        d = dict(delay=gs_delay(mi['delay_ms'] - mi['depth_ms'] / 2 + INS_DLY), rate=gs_rate(mi['lfo_hz']), depth=gs_depth(mi['depth_ms']), fb=0)
    lv = ty[n]['mu']['level_db']
    if lv < -40:                                           # システムで測れない種類: Insertion の大きさを読み替える
        lv = ins[n]['level_db'] + INS_LV
    scl = 64 * 10 ** ((lv - lv64) / 20)
    d.update(fam=fam, lpf=0, src=src, scale=max(1, min(255, round(scl))), mu=m, mu_level_target=lv)
    types[n] = d
if args.closed:
    meas = json.load(open(args.closed))
    prev = json.load(open(args.prev))['types']
    for n, d in types.items():
        if n in args.fresh.split(','):
            continue
        diff = d['mu_level_target'] - meas[n]['sc']['level_db']
        d['scale'] = max(1, min(255, round(prev[n]['scale'] * 10 ** (diff / 20))))

lut = {'rate': [], 'depth': [], 'fb': [], 'delay': []}
for fam in range(4):
    a, b, c = COEF[fam]
    lut['rate'].append([gs_rate(a * T1[v]) for v in range(128)])
    lut['fb'].append([fb_lut(fam, v) for v in range(128)])
    lut['depth'].append([gs_depth(b * v) for v in range(128)])
    lut['delay'].append([gs_delay(c + T2[v]) for v in range(128)])

out = dict(about='XG の Chorus の校正 (第 112 回、local/analysis/xg_calib/cho_fit.py が作る)。types: 種類 → 系統と GS の Pre-LPF / Feedback / '
                 'Delay / Rate / Depth と大きさの倍率 (mu は MU1000 の測定)。lut: 系統 (0 Chorus / 1 Celeste / 2 Flanger / 3 その他) ごとの '
                 'XG の P1 (Rate) / P2 (Depth) / P3 (Feedback) / P4 (Delay) → GS の値。coef: 系統ごとの MU1000 の LFO の倍率・揺れ ms / P2・d_min − table#2',
           coef=COEF, gs=dict(rate_hz_per_step=RATE_HZ, depth_ms_per_step=DEPTH_MS), types=types, lut=lut)
json.dump(out, open('../../definitions/xg_chorus_calib.json', 'w'), indent=1, ensure_ascii=False)
print('Insertion → システム: 遅れ +%.2f ms、大きさ %+.1f dB' % (INS_DLY, INS_LV))
print('GS: Rate %.4f Hz / 段、Depth %.4f ms / 段' % (RATE_HZ, DEPTH_MS))
for f, (a, b, c) in enumerate(COEF):
    print(f'系統 {f}: LFO x {a:.3f}、揺れ {b:.4f} ms / P2、d_min = {c:.2f} + table#2')
for n, d in types.items():
    m = d['mu']
    print(f"{n:11s} 系統 {d['fam']} {d['src']:2s}  Delay {d['delay']:3d} Rate {d['rate']:3d} Depth {d['depth']:3d} FB {d['fb']:3d} "
          f"倍率 {d['scale']:3d}   MU 最短 {m['d_min']:5.1f} ms {m['lfo_hz']:4.2f} Hz 揺れ {m['depth_ms']:4.1f} ms FB {m['fb']:.2f} 大 {m['level_db']:+5.1f}")
