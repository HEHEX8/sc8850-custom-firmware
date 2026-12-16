#!/usr/bin/env python3
"""強さ (ベロシティ) による大きさの変わり方を MU1000 と 8850 で測る (第 112 回)。XG の基本の音色 (LSB 0) を PC 2 つおきに 64 音色。
各音色で C4 を強さ 32 / 64 / 96 / 127 で 0.4 秒ずつ (離したら All Sound Off)。大きさは 0.05〜0.35 秒のエネルギー (左右の合計、dB)。

    local/venv/bin/python vel_curve.py [最初 個数]      → results/vel_curve.json (追記)
"""
import json
import os
import sys
import numpy as np
import dual as D

VELS = (32, 64, 96, 127)
SLOT_N = 0.5
BATCH = 16
PCS = list(range(0, 128, 2))
PATH = 'results/vel_curve.json'


def events(pcs):
    ev = [(-1.0, bytes.fromhex('b0 5b 00')), (-0.98, bytes.fromhex('b0 5d 00')), (-0.96, bytes.fromhex('b0 5e 00')), (-0.94, bytes.fromhex('b0 07 64')),
          (-0.92, bytes.fromhex('b0 0b 7f')), (-0.9, bytes.fromhex('b0 0a 40'))]
    for k, pc in enumerate(pcs):
        t = k * (0.1 + SLOT_N * len(VELS))
        ev += [(t, bytes.fromhex('b0 00 00')), (t + 0.005, bytes.fromhex('b0 20 00')), (t + 0.01, bytes([0xc0, pc]))]
        for j, v in enumerate(VELS):
            on = t + 0.1 + SLOT_N * j
            ev += [(on, bytes([0x90, 60, v])), (on + 0.4, bytes([0x80, 60, 0])), (on + 0.405, bytes.fromhex('b0 78 00'))]
    return ev


def level(a, t):
    s, e = int((0.42 + t + 0.05) * 32000), int((0.42 + t + 0.35) * 32000)
    return float(10 * np.log10(np.mean(np.sum(a[s:e] ** 2, 1)) + 1e-20))


if __name__ == '__main__':
    first = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    count = int(sys.argv[2]) if len(sys.argv) > 2 else len(PCS)
    out = json.load(open(PATH)) if os.path.exists(PATH) else {}
    pcs = [p for p in PCS[first:first + count] if str(p) not in out]
    for b in range(0, len(pcs), BATCH):
        ps = pcs[b:b + BATCH]
        r = D.run(f'vel_{ps[0]}', events(ps), len(ps) * (0.1 + SLOT_N * len(VELS)) + 0.5, setup_wait=2.0)
        for k, pc in enumerate(ps):
            t = k * (0.1 + SLOT_N * len(VELS))
            out[str(pc)] = {dev: [level(r[dev], t + 0.1 + SLOT_N * j) for j in range(len(VELS))] for dev in r}
        json.dump(out, open(PATH, 'w'), indent=1)
        print(ps[0], len(out), flush=True)
