#!/usr/bin/env python3
"""XG の音色ごとに、MU1000 の録音にいちばん近い 8850 の音色を探す (第 112 回)。
MU1000 の物差しは voice_levels.py の録音 (local/hwtest/xg_calib/vlev_N_mu.wav) から emu_tones.feat で出す。8850 の候補はエミュの
results/emu_tones_gs.json (GS の 1612 音色)、今の写し方は results/emu_tones_xg.json。
距離 = 帯域の形 (100 Hz〜10 kHz) の差の RMS (dB) + 0.5 x 時間の形 (0〜0.5 秒) の差の RMS (dB)、C3 と C5 の平均。

    local/venv/bin/python tone_match.py check      (エミュと実機の 8850 の物差しの差)
    local/venv/bin/python tone_match.py match      → results/tone_match.json と、差し替えの候補の表
"""
import json
import sys
import numpy as np
import dual as D
import emu_tones as E
import voice_levels as V

T0 = 2.0                                     # voice_levels の setup_wait
B_SEL = [k for k, c in enumerate(E.BANDS) if 100 <= c <= 10000]


def rec(name, dev):
    a = D.load(f'{D.OUT}/{name}_{dev}.wav')
    a = a[int((T0 + 0.6 - 0.3) * 32000):]
    return D.mark_start(a)


def hw_feats(dev):
    """voice_levels の録音から、音色ごとの物差し"""
    done = json.load(open(V.PATH))
    out = {}
    for b in range(0, len(V.VOICES), V.BATCH):
        vs = V.VOICES[b:b + V.BATCH]
        if f"{vs[-1]['msb']} {vs[-1]['lsb']} {vs[-1]['program']}" not in done:
            break
        a = rec(f'vlev_{b}', dev)
        for k, v in enumerate(vs):
            out[f"{v['msb']} {v['lsb']} {v['program']}"] = [E.feat(a, 0.42 + k * V.SLOT + 0.1 + 0.6 * j) for j in range(len(V.KEYS))]
    return out


def dist(fa, fb):
    d = []
    for a, b in zip(fa, fb):
        sa, sb = np.array(a['shape'])[B_SEL], np.array(b['shape'])[B_SEL]
        sa, sb = sa - sa.mean(), sb - sb.mean()
        d.append(np.sqrt(np.mean((sa - sb) ** 2)) + 0.5 * np.sqrt(np.mean((np.array(a['env']) - np.array(b['env'])) ** 2)))
    return float(np.mean(d))


if __name__ == '__main__':
    mode = sys.argv[1]
    xg = json.load(open('results/emu_tones_xg.json'))
    if mode == 'check':
        sc = hw_feats('sc')
        lv = [abs(sc[k][j]['level'] - xg[k]['feat'][j]['level']) for k in sc for j in range(2)]
        ds = [dist(sc[k], xg[k]['feat']) for k in sc]
        print(f'{len(sc)} 音色: 大きさの差 中央 {np.median(lv):.2f} dB / 95 % {np.percentile(lv, 95):.2f} dB、形の距離 中央 {np.median(ds):.2f} / 95 % {np.percentile(ds, 95):.2f}')
        sys.exit()
    gs = json.load(open('results/emu_tones_gs.json'))
    mu = hw_feats('mu')
    names = {f"{v['msb']} {v['lsb']} {v['program']}": v['name'] for v in V.VOICES}
    out = {}
    for k, fm in mu.items():
        cur = dist(fm, xg[k]['feat'])
        pc = int(k.split()[2]) - 1
        # 候補は同じプログラム番号 (同じ楽器の Roland のバリエーション) だけ: 帯域と時間の形だけでは楽器の違いを区別できない
        # (全部から選ぶと Tuba → Oboe、Woodblock → Gt.StrokeNz のような差し替えが出た)
        ranked = sorted(((dist(fm, g['feat']), gk) for gk, g in gs.items() if g['sel'][2] == pc), key=lambda x: x[0])
        best, bk = ranked[0]
        out[k] = dict(name=names[k], current=round(cur, 2), best=round(best, 2), best_entry=bk, best_name=gs[bk]['name'], best_sel=gs[bk]['sel'],
                      top5=[(round(d, 2), gs[g]['name'], g) for d, g in ranked[:5]])
    json.dump(out, open('results/tone_match.json', 'w'), indent=1, ensure_ascii=False)
    better = sorted(((v['current'] - v['best'], k) for k, v in out.items() if v['current'] - v['best'] > 3.0), reverse=True)
    print(f'{len(out)} 音色のうち、今より 3 以上近い候補があるもの {len(better)}')
    for g, k in better[:60]:
        v = out[k]
        print(f"  {k:10s} {v['name']:9s} 今 {v['current']:5.2f} → {v['best_name']:12s} {v['best']:5.2f}  ({v['best_entry']})")
