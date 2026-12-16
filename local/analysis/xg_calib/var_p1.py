#!/usr/bin/env python3
"""Variation の種類で P1 などを動かし、var_compare の物差し (尾の大きさ・t20 など) で測る (第 112 回)。

    local/venv/bin/python var_p1.py mu|sc MSBLSB 番地 値,値,...      → results/var_p1_<dev>_<MSBLSB>_<番地>.json
例: var_p1.py mu 0100 42 0,10,20,30,40,50,60,69 --rev   (HALL1 の Reverb Time。--rev: 持続音なし、RT60 の物差し measure.wet_stats)
"""
import json
import os
import sys
import numpy as np
import dual as D
import var_capture as V
import var_compare as C

import measure as M


def rev_events(msb, lsb):
    """Reverb 系: 持続音なし (残響の尾に重なる)、Claves だけ"""
    return [e for e in V.events(msb, lsb) if e[0] < 1.0]


def rev_stats(a, ref):
    s = M.wet_stats(M.mono(a), M.mono(ref), secs=4.0)
    return {k: v for k, v in s.items() if not k.endswith(('_lo', '_mid', '_hi'))}


def tone_events(msb, lsb):
    """揺れ系 (Tremolo / Auto Pan など): 衝撃なし、Organ C4 を 0〜4 秒"""
    return [e for e in V.events(msb, lsb) if e[0] < 0] + [(0.0, bytes.fromhex('90 3c 64')), (4.0, bytes.fromhex('80 3c 00'))]


def tone_stats(a, ref):
    """0.8〜3.8 秒の音量の揺れ (5 ms ごとの dB、左右それぞれ): 速さ (Hz、0.3〜20 Hz の山) と深さ (標準偏差 dB、左右の大きい方)、持続音の大きさ (dB)"""
    t0 = M.onset(M.mono(a), 0.32)
    y = a[int((t0 + 0.8) * M.SR):int((t0 + 3.8) * M.SR)]
    best = dict(am_hz=0.0, am_db=0.0)
    for ch in (0, 1):
        k = len(y) // 160
        e = 10 * np.log10(np.mean(y[:k * 160, ch].reshape(k, 160) ** 2, 1) + 1e-20)
        e = e - e.mean()
        F = np.abs(np.fft.rfft(e * np.hanning(k), 8192))
        f = np.fft.rfftfreq(8192, 0.005)
        sel = (f > 0.3) & (f < 20)
        if e.std() > best['am_db']:
            best = dict(am_hz=float(f[sel][np.argmax(F[sel])]), am_db=float(e.std()))
    best['level_db'] = float(10 * np.log10(np.mean(y ** 2) + 1e-20))
    return best


if __name__ == '__main__':
    rev = '--rev' in sys.argv
    tone = '--tone' in sys.argv
    argv = [a for a in sys.argv if a not in ('--rev', '--tone')]
    dev, typ, lo, vals = argv[1], argv[2], int(argv[3], 16), [int(v) for v in argv[4].split(',')]
    msb, lsb = int(typ[:2], 16), int(typ[2:], 16)
    ref = np.load(f'{V.OUT}/{dev}_0000.npy').astype(float)
    path = f'results/var_p1_{dev}_{typ}_{lo:02x}{"_tone" if tone else ""}.json'
    out = json.load(open(path)) if os.path.exists(path) else {}
    for v in vals:
        if str(v) in out:
            continue
        base = rev_events(msb, lsb) if rev else tone_events(msb, lsb) if tone else V.events(msb, lsb)
        ev = base + ([(-0.4, D.xg((2, 1, lo), 0, v))] if v >= 0 else [])   # -1: 送らない (種類の既定)。種類の切り替えの約 1 秒あと
        r = D.run(f'vp1_{dev}_{typ}_{lo:02x}_{v}{"t" if tone else ""}', ev, 4.5 if (rev or tone) else 5.0, setup_wait=2.5, devs=(dev,))[dev]
        s = rev_stats(r, ref) if rev else tone_stats(r, ref) if tone else C.stats(r, ref)
        out[str(v)] = s
        print(v, {k: round(x, 2) for k, x in s.items()}, flush=True)
        json.dump(out, open(path, 'w'), indent=1)
