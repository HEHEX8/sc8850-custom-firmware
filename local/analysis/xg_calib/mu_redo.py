#!/usr/bin/env python3
"""MU1000 だけ測り直す (第 112 回): 2026-10-22 9:50〜11:15 は SD-90 の AFX (Center Canceler) が MU1000 の入力にかかっていた。
CC74 / CC71 の効き方 (cc_curve と同じ刺激)、音色ごとの強さ (voice_vel2 と同じ)、CC7 / CC11 (vol_curve と同じ)。8850 は前の測定のまま使う。

    local/venv/bin/python mu_redo.py      → results/cc_curve_mu.json、voice_vel2_mu.json、vol_curve_mu.json
"""
import json
import dual as D
import cc_curve as CC


def run(name, ev):
    return CC.stat(D.run(name, ev, 2.0, setup_wait=1.5, devs=('mu',))['mu'])


def head(prog, bank=None):
    s = ([(-0.7, bytes([0xb0, 0, bank[0]])), (-0.68, bytes([0xb0, 32, bank[1]]))] if bank else []) + [(-0.66, bytes([0xc0, prog]))]
    return s + [(-0.62, bytes.fromhex('b0 5b 00')), (-0.6, bytes.fromhex('b0 5d 00')), (-0.58, bytes.fromhex('b0 5e 00'))]


if __name__ == '__main__':
    out = {}
    for prog in (0x51, 0x00):
        for cc, vals in ((74, (0, 16, 32, 40, 48, 56, 64, 80, 96, 127)), (71, (0, 32, 64, 80, 96, 110, 127))):
            for v in vals:
                out[f'{prog} {cc} {v}'] = {'mu': run(f'rcc{prog}_{cc}_{v}', head(prog) + [(-0.5, bytes([0xb0, cc, v])), (0.0, bytes.fromhex('90 3c 64')), (1.5, bytes.fromhex('80 3c 00'))])}
                print(prog, cc, v, round(out[f'{prog} {cc} {v}']['mu']['hi'], 1), flush=True)
    json.dump(out, open('results/cc_curve_mu.json', 'w'), indent=1)
    out = {}
    for msb, lsb, pc, key in ((0, 0, 29, 0x34), (0, 41, 28, 0x4a), (0, 96, 111, 0x48), (0, 0, 27, 0x40), (0, 0, 87, 0x3c)):
        for vel in (64, 100, 127):
            out[f'{msb} {lsb} {pc} {vel}'] = {'mu': run(f'rvel_{msb}_{lsb}_{pc}_{vel}', head(pc, (msb, lsb)) + [(0.0, bytes([0x90, key, vel])), (1.5, bytes([0x80, key, 0]))])['level']}
    json.dump(out, open('results/voice_vel2_mu.json', 'w'), indent=1)
    out = {}
    for cc in (7, 11):
        for v in (127, 100, 80, 64, 48, 32, 16):
            out[f'{cc} {v}'] = {'mu': run(f'rvol{cc}_{v}', head(0x51) + [(-0.5, bytes([0xb0, cc, v])), (0.0, bytes([0x90, 0x3c, 100])), (1.5, bytes([0x80, 0x3c, 0]))])['level']}
    json.dump(out, open('results/vol_curve_mu.json', 'w'), indent=1)
    print('終わり')
