#!/usr/bin/env python3
"""MU1000 だけ: XG の Reverb Time (02 01 02、P1) → RT60 (第 111 回)。種類ごと。刺激は rev_types と同じ。

    local/venv/bin/python mu_rev_time.py      → results/mu_rev_time.json
"""
import json
import dual as D
import measure as M
import rev_types as RT

TYPES = ['HALL1', 'ROOM1', 'PLATE', 'STAGE1']
VALUES = [0, 10, 20, 30, 40, 50]

if __name__ == '__main__':
    dry = M.mono(D.run('mu_dry', RT.stimulus([], 0), 7.0, devs=('mu',))['mu'])
    out = {}
    for n in TYPES:
        msb, lsb = RT.TYPES[n]
        for v in VALUES:
            x = M.mono(D.run(f'mu_rt_{n}_{v}', RT.stimulus([D.xg((2, 1, 0), msb, lsb), D.xg((2, 1, 2), v)]), 9.0, devs=('mu',))['mu'])
            st = M.wet_stats(x, dry, 8.5)
            out[f'{n} {v}'] = {k: round(val, 3) for k, val in st.items()}
            print(f"{n} P1 {v:2d}: RT60 {st['rt']:.2f}  大きさ {st['level']:+.1f} dB  深さ {st['depth']:.0f}", flush=True)
    json.dump(out, open('results/mu_rev_time.json', 'w'), indent=1)
