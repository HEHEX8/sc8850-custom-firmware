#!/usr/bin/env python3
"""XG の Reverb Time (P1) と Return を、MU1000 と 8850 に同時に流して比べる (第 111 回、校正の確かめ)。

    local/venv/bin/python rev_p1.py p1 | ret      → results/rev_p1_<名前>.json (REV_TAG で名前)
"""
import json
import os
import sys
import dual as D
import rev_types as RT

P1_TYPES, P1_VALUES = ['HALL1', 'ROOM1', 'PLATE', 'STAGE1'], [0, 10, 20, 30, 40, 50]
RETURNS = [32, 64, 96, 127]

if __name__ == '__main__':
    mode, tag = sys.argv[1], os.environ.get('REV_TAG', 'now')
    out = {}
    if mode == 'p1':
        for n in P1_TYPES:
            msb, lsb = RT.TYPES[n]
            for v in P1_VALUES:
                r = RT.measure(f'p1_{n}_{v}', [D.xg((2, 1, 0), msb, lsb), D.xg((2, 1, 2), v)], secs=9.0, repeats=2)
                out[f'{n} {v}'] = r
                print(f"{n} P1 {v:2d}: RT60 MU {r['mu']['rt']:.2f} / SC {r['sc']['rt']:.2f}  大きさ {r['mu']['level']:+.1f} / {r['sc']['level']:+.1f}", flush=True)
    else:
        for v in RETURNS:
            r = RT.measure(f'ret_{v}', [D.xg((2, 1, 0), 1, 0), D.xg((2, 1, 0x0c), v)], repeats=2)
            out[f'return {v}'] = r
            print(f"Return {v:3d}: 大きさ MU {r['mu']['level']:+.1f} / SC {r['sc']['level']:+.1f}  RT60 {r['mu']['rt']:.2f} / {r['sc']['rt']:.2f}", flush=True)
    json.dump(out, open(f'results/rev_{mode}_{tag}.json', 'w'), indent=1)
