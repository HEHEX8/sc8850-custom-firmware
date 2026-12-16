#!/usr/bin/env python3
"""8850 だけ、GS モード: Chorus の Rate / Depth / Delay / Feedback / Level を 1 つずつ動かし、cho_meas の物差しで測る (第 112 回)。
基準は Chorus1 の型 (Macro 0) を選んだあと、Pre-LPF 0、Level 64、Feedback 0、Delay 80、Rate 3、Depth 19 (動かす 1 つ以外はこの値)。

    local/venv/bin/python gs_cho_sweep.py [rate|depth|delay|fb|level ...]      → results/gs_cho_sweep.json (追記)
"""
import json
import os
import sys
import dual as D
import cho_meas as CM

ADDR = dict(lpf=0x39, level=0x3a, fb=0x3b, delay=0x3c, rate=0x3d, depth=0x3e)
BASE = dict(lpf=0, level=64, fb=0, delay=80, rate=3, depth=19)
SWEEP = dict(rate=[0, 3, 8, 16, 32, 64, 96, 127], depth=[0, 10, 19, 40, 64, 96, 127], delay=[0, 10, 20, 40, 60, 80, 100, 115, 127],
             fb=[0, 16, 32, 64, 96, 127], level=[32, 64, 96, 127])


def setup(vals):
    s = [D.gs((0x40, 0x01, 0x38), 0)]
    for k in ('lpf', 'level', 'fb', 'delay', 'rate', 'depth'):
        s.append(D.gs((0x40, 0x01, ADDR[k]), vals[k]))
    return s


if __name__ == '__main__':
    path = 'results/gs_cho_sweep.json'
    out = json.load(open(path)) if os.path.exists(path) else {}
    for what in sys.argv[1:] or list(SWEEP):
        for v in SWEEP[what]:
            vals = dict(BASE, **{what: v})
            r = CM.measure(f'gscho_{what}{v}', setup(vals), devs=('sc',), reset=D.GS_RESET)['sc']
            out[f'{what}={v}'] = r
            print(what, v, r, flush=True)
            json.dump(out, open(path, 'w'), indent=1)
