#!/usr/bin/env python3
"""XG の Reverb の 12 種類を、MU1000 と SC-8850 に同時に流して測る (第 111 回)。既定のパラメーター (種類を選んだときの値)、Return 64。

    local/venv/bin/python rev_types.py [種類の名前...]
刺激: ch10 の Claves、Reverb の送り 127 (と、差し引き用に 0)、Chorus / Variation の送り 0。結果は results/rev_types.json
"""
import json
import os
import sys
import numpy as np
import dual as D
import measure as M

TYPES = {'HALL1': (1, 0), 'HALL2': (1, 1), 'ROOM1': (2, 0), 'ROOM2': (2, 1), 'ROOM3': (2, 2), 'STAGE1': (3, 0), 'STAGE2': (3, 1),
         'PLATE': (4, 0), 'WHITE ROOM': (0x10, 0), 'TUNNEL': (0x11, 0), 'CANYON': (0x12, 0), 'BASEMENT': (0x13, 0)}
def setup(send):
    """ch10 のドラム (Standard Kit) の Claves (鍵 75): 尾が短い (MU1000 30 ms、SC-8850 50 ms)。鍵ごとの Reverb の送りは XG のドラム・セットアップで 127"""
    return [bytes.fromhex('b9 00 7f'), bytes.fromhex('b9 20 00'), bytes.fromhex('c9 00'), bytes([0xb9, 0x5b, send]), bytes.fromhex('b9 5d 00'),
            bytes.fromhex('b9 5e 00'), bytes.fromhex('b9 07 7f'), D.xg((0x30, 0x4b, 0x05), 0x7f), D.xg((0x30, 0x4b, 0x06), 0), D.xg((0x30, 0x4b, 0x07), 0)]


NOTE = [(0.0, bytes.fromhex('99 4b 7f')), (0.05, bytes.fromhex('89 4b 00'))]


def stimulus(extra, send=127):
    """送り 0 で空打ちを 1 発 (MU1000 は XG On の直後の最初の 1 発だけ大きさが 2〜7 dB 揺れる)、それから送りと種類を設定して本番の 1 発"""
    pre = [(-1.6 + 0.01 * k, m) for k, m in enumerate(setup(0))] + [(-1.3, bytes.fromhex('99 4b 7f')), (-1.25, bytes.fromhex('89 4b 00'))]
    return pre + [(-0.7, bytes([0xb9, 0x5b, send]))] + [(-0.5 + 0.02 * k, m) for k, m in enumerate(extra)] + NOTE


REPEATS = 3


def measure(name, extra, secs=7.0, repeats=REPEATS):
    """送り 0 と 127 の組を repeats 回。MU1000 は XG On ごとに直接音が ±1.5 dB、RT60 が ±5 % 揺れるので、組ごとに測って中央値"""
    per = {'mu': [], 'sc': []}
    for k in range(repeats):
        d = D.run(f'{name}_dry{k}', stimulus([], 0), secs, setup_wait=2.5)
        w = D.run(f'{name}_{k}', stimulus(extra), secs, setup_wait=2.5)
        for dev in per:
            per[dev].append(M.wet_stats(M.mono(w[dev]), M.mono(d[dev]), secs - 0.5))
    res = {}
    for dev, sts in per.items():
        res[dev] = {key: round(float(np.nanmedian([st[key] for st in sts])), 3) for key in sts[0]}
        res[dev]['level_spread'] = round(float(np.ptp([st['level'] for st in sts])), 2)
    return res


if __name__ == '__main__':
    os.makedirs('results', exist_ok=True)
    names = sys.argv[1:] or list(TYPES)
    out = {}
    for n in names:
        msb, lsb = TYPES[n]
        out[n] = measure('rev_' + n.replace(' ', '_'), [D.xg((2, 1, 0), msb, lsb)])
        m, s = out[n]['mu'], out[n]['sc']
        print(f"{n:11s} RT60 MU {m['rt']:5.2f} / SC {s['rt']:5.2f}  低 {m['rt_lo']:5.2f}/{s['rt_lo']:5.2f}  中 {m['rt_mid']:5.2f}/{s['rt_mid']:5.2f}  "
              f"高 {m['rt_hi']:5.2f}/{s['rt_hi']:5.2f}  大きさ {m['level']:+5.1f}/{s['level']:+5.1f} dB  極大 {m['peak_ms']:.0f}/{s['peak_ms']:.0f} ms  "
              f"深さ {m['depth']:.0f}/{s['depth']:.0f}  ばらつき {m['level_spread']:.1f}/{s['level_spread']:.1f} dB", flush=True)
    json.dump(out, open(os.environ.get('REV_OUT', 'results/rev_types.json'), 'w'), indent=1, ensure_ascii=False)
