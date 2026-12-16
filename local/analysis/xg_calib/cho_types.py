#!/usr/bin/env python3
"""XG の Chorus の 14 種類を MU1000 と 8850 で (既定のパラメーター)、さらに MU1000 だけで P1〜P4 を動かして測る (第 112 回、cho_meas の物差し)。

    local/venv/bin/python cho_types.py types | params      → results/cho_types_<CHO_TAG>.json / results/cho_params_mu.json
"""
import json
import os
import sys
import dual as D
import cho_meas as CM

TYPES = {'CHORUS1': (0x41, 0), 'CHORUS2': (0x41, 1), 'CHORUS3': (0x41, 2), 'CHORUS4': (0x41, 8), 'CELESTE1': (0x42, 0), 'CELESTE2': (0x42, 1),
         'CELESTE3': (0x42, 2), 'CELESTE4': (0x42, 8), 'FLANGER1': (0x43, 0), 'FLANGER2': (0x43, 1), 'FLANGER3': (0x43, 8), 'SYMPHONIC': (0x44, 0),
         'PHASER1': (0x48, 0), 'ENS DETUNE': (0x57, 0)}
# MU1000: CHORUS1 で P1 (LFO の速さ)・P2 (深さ)・P3 (Feedback)・P4 (Delay Offset) を 1 つずつ
PARAMS = {0x22: [0, 6, 16, 32, 63], 0x23: [0, 27, 54, 90, 127], 0x24: [1, 40, 64, 77, 100, 127], 0x25: [0, 20, 50, 80, 106, 127]}


def run(name, extra, devs):
    r = CM.measure(name, extra, devs=devs)
    return {d: r[d] for d in devs}


if __name__ == '__main__':
    mode = sys.argv[1]
    if mode == 'types':
        path = f"results/cho_types_{os.environ.get('CHO_TAG', 'now')}.json"
        out = {}
        for n, (msb, lsb) in TYPES.items():
            out[n] = run('cho_' + n.replace(' ', '_'), [D.xg((2, 1, 0x20), msb, lsb)], ('mu', 'sc'))
            print(n, out[n], flush=True)
            json.dump(out, open(path, 'w'), indent=1)
    elif mode == 'params2':     # 系統ごと (Celeste / Flanger / Symphonic): P1 と P2 と P4
        path = 'results/cho_params2_mu.json'
        out = {}
        for n in ('CELESTE1', 'FLANGER1', 'SYMPHONIC'):
            msb, lsb = TYPES[n]
            for lo, vals in ((0x25, [0, 30, 64, 100, 127]), (0x22, [0, 10, 40]), (0x23, [0, 64, 127])):
                if n == 'SYMPHONIC' and lo == 0x25:
                    lo = 0x24                   # SYMPHONIC は P3 が Delay Offset
                for v in vals:
                    k = f'{n} {lo:02x}={v}'
                    out[k] = run(f'chop2_{n}_{lo:02x}_{v}', [D.xg((2, 1, 0x20), msb, lsb), D.xg((2, 1, lo), v)], ('mu',))
                    print(k, out[k], flush=True)
                    json.dump(out, open(path, 'w'), indent=1)
    else:
        path = 'results/cho_params_mu.json'
        out = {}
        for lo, vals in PARAMS.items():
            for v in vals:
                k = f'{lo:02x}={v}'
                out[k] = run(f'chop_{lo:02x}_{v}', [D.xg((2, 1, 0x20), 0x41, 0), D.xg((2, 1, lo), v)], ('mu',))
                print(k, out[k], flush=True)
                json.dump(out, open(path, 'w'), indent=1)
