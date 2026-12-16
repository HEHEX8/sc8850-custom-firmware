#!/usr/bin/env python3
"""XG のドラム・キットの鍵ごとの大きさと形を MU1000 と 8850 で測る (第 112 回)。
ch10、各鍵を強さ 100 で鳴らし (0.1 秒で離す)、0.45 秒で All Sound Off。大きさ = 打った瞬間から 0.25 秒のエネルギー (左右の合計、dB)。
形は emu_tones.feat と同じ物差し (0〜0.5 秒)。

    local/venv/bin/python drum_levels.py [キット ...]      (キット = "MSB PC"、既定は XG の基本の 9 つ)  → results/drum_levels.json (追記)
"""
import json
import os
import sys
import numpy as np
import dual as D
import emu_tones as E

KITS = {'127 0': 'StdKit1', '127 1': 'StdKit2', '127 8': 'RoomKit', '127 16': 'RockKit', '127 24': 'ElctrKit', '127 25': 'AnalgKit',
        '127 32': 'JazzKit', '127 40': 'BrushKit', '127 48': 'ClscKit'}
KEYS = range(27, 88)
SLOT = 0.5
PATH = 'results/drum_levels.json'


def events(msb, pc):
    ev = [(-1.0, bytes([0xb9, 0, msb])), (-0.98, bytes([0xb9, 32, 0])), (-0.96, bytes([0xc9, pc])), (-0.94, bytes.fromhex('b9 5b 00')),
          (-0.92, bytes.fromhex('b9 5d 00')), (-0.9, bytes.fromhex('b9 5e 00')), (-0.88, bytes.fromhex('b9 07 64')), (-0.86, bytes.fromhex('b9 0a 40'))]
    for k, key in enumerate(KEYS):
        t = k * SLOT
        ev += [(t, bytes([0x99, key, 100])), (t + 0.1, bytes([0x89, key, 0])), (t + 0.45, bytes.fromhex('b9 78 00'))]
    return ev


def stats(a, t):
    s = int((0.42 + t) * D.SR if hasattr(D, 'SR') else (0.42 + t) * 32000)
    y = a[s:s + int(0.25 * 32000)]
    lvl = float(10 * np.log10(np.mean(np.sum(y ** 2, 1)) + 1e-20))
    return dict(level=lvl, **{k: v for k, v in E.feat(a, 0.42 + t).items() if k != 'level'})


if __name__ == '__main__':
    kits = sys.argv[1:] or list(KITS)
    out = json.load(open(PATH)) if os.path.exists(PATH) else {}
    for kit in kits:
        msb, pc = (int(x) for x in kit.split())
        r = D.run(f'dlev_{msb}_{pc}', events(msb, pc), len(KEYS) * SLOT + 0.5, setup_wait=2.0)
        out[kit] = {str(key): {dev: stats(r[dev], k * SLOT) for dev in r} for k, key in enumerate(KEYS)}
        json.dump(out, open(PATH, 'w'), indent=1)
        print(kit, KITS.get(kit, ''), flush=True)
