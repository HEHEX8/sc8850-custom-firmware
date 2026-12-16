#!/usr/bin/env python3
"""曲のパートを 1 つずつ鳴らして MU1000 と SC-8850 の大きさを比べる (第 112 回、「音量差」の調べ)。
SMF の設定 (SysEx・CC・音色) は全部残し、ノートだけを 1 チャンネルに絞り、頭 SECS 秒で切った SMF を作って 2 台に同時に流す。
大きさは鳴っている区間 (最大の −40 dB より上の 100 ms) の RMS の平均 (dB)。2 台の全体の差 (全パートを鳴らした録音の差) を引いた「パートの差」も出す。

    local/venv/bin/python local/analysis/xg_hw/part_levels.py 曲 [秒=40]     → local/hwtest/xgdata/parts/<曲>/ と表 (results は同じ所の levels.json)
"""
import json
import os
import subprocess
import sys
import time
import numpy as np

R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/local/analysis/xg_calib')
sys.path.insert(0, f'{R}/local/analysis/xg_hw')
sys.path.insert(0, f'{R}/tools')
import toolpath  # noqa: E402,F401
import dual as D  # noqa: E402
import song_dual as S  # noqa: E402
import smf_to_xptrace as X  # noqa: E402


def timed(path):
    evs, tempos, div = X.events(path)
    out, ti, sec, last, us = [], 0, 0.0, 0, tempos[0][1] if tempos[0][0] == 0 else 500000
    tl = [t for t in tempos]
    for t, b, port in evs:
        while ti < len(tl) and tl[ti][0] <= t:
            sec += (tl[ti][0] - last) * us / div / 1e6
            last, us = tl[ti]
            ti += 1
        out.append((sec + (t - last) * us / div / 1e6, b))
    return out


def solo(evs, ch, secs):
    keep = []
    for t, b in evs:
        if t > secs:
            break
        if b[0] & 0xf0 in (0x80, 0x90) and (b[0] & 15) != ch:
            continue
        keep.append((t, b))
    return keep


def record(name, smf, secs):
    recs = []
    for dev, inp in (('mu', D.MU_IN), ('sc', D.SC_IN)):
        out = f'{name}_{dev}.wav'
        p = subprocess.Popen([f'{R}/local/bin/audiorec', inp, str(secs + 2), out], stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        recs.append((p, out))
    time.sleep(0.3)
    plays = [subprocess.Popen([f'{R}/local/bin/smfplay', port, smf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for port in (D.MU_PORT, D.SC_PORT)]
    for p, _ in recs:
        p.communicate()
    for p in plays:
        p.wait()
    S.silence()
    return [o for _, o in recs]


def level(path):
    x = D.load(path).mean(1)
    n = len(x) // 3200
    e = 10 * np.log10(np.mean(x[:n * 3200].reshape(n, 3200) ** 2, 1) + 1e-20)
    e = e[e > e.max() - 40]
    return float(10 * np.log10(np.mean(10 ** (e / 10)))) if len(e) else float('nan')


if __name__ == '__main__':
    song = sys.argv[1]
    secs = float(sys.argv[2]) if len(sys.argv) > 2 else 40.0
    out = f'{R}/local/hwtest/xgdata/parts/{song}'
    os.makedirs(out, exist_ok=True)
    evs = timed(S.song_path(S.SONGS[song][0]))
    used = sorted({b[0] & 15 for t, b in evs if b[0] & 0xf0 == 0x90 and t <= secs})
    D.sd90_mix()
    S.silence()
    res = {}
    only = [int(c) - 1 for c in os.environ.get('PARTS', '').split(',') if c]   # PARTS=12,5: そのチャンネルだけ (1 から)
    for ch in ['all'] + (only or used):
        sel = [(t, b) for t, b in evs if t <= secs] if ch == 'all' else solo(evs, ch, secs)
        smf = f'{out}/{ch}.mid'
        D.write_smf([(t + 0.5, b) for t, b in sel], smf)
        mu, sc = record(f'{out}/{ch}', smf, secs + 0.5)
        res[str(ch)] = dict(mu=level(mu), sc=level(sc))
        print(ch, round(res[str(ch)]['mu'], 1), round(res[str(ch)]['sc'], 1), flush=True)
        json.dump(res, open(f'{out}/levels.json', 'w'), indent=1)
    off = res['all']['sc'] - res['all']['mu']
    print(f'{song}: 全体の差 (8850 − MU1000) {off:+.1f} dB。パートごとの差から全体の差を引いた値 (+ は 8850 で大きい)')
    for ch in (only or used):
        r = res[str(ch)]
        print(f'  ch{ch + 1:2d}  MU {r["mu"]:6.1f}  SC {r["sc"]:6.1f}  差 {r["sc"] - r["mu"] - off:+5.1f}')
