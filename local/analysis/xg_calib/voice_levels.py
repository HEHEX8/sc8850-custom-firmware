#!/usr/bin/env python3
"""XG の音色ごとの大きさを MU1000 と 8850 で測る (第 112 回、音色の大きさをそろえる)。音色は local/definitions/xg_voices_mu2000.json (1065、MSB 0)。
1 回の録音に BATCH 音色: 各音色で C3 と C5 を強さ 100 で 0.5 秒ずつ (離したら All Sound Off で余韻を切る)、Reverb / Chorus / Variation の送り 0。
大きさ = 音の出だしから 0.15〜0.5 秒の左右の合計のエネルギー (dB)。

    local/venv/bin/python voice_levels.py [最初 個数]      → results/voice_levels.json (追記)
"""
import json
import os
import sys
import numpy as np
import dual as D
import measure as M

BATCH = 40
SLOT = 1.3
KEYS = (48, 72)
VOICES = json.load(open('../../definitions/xg_voices_mu2000.json'))
PATH = 'results/voice_levels.json'


def events(vs):
    ev = [(-1.0, bytes.fromhex('b0 5b 00')), (-0.98, bytes.fromhex('b0 5d 00')), (-0.96, bytes.fromhex('b0 5e 00')), (-0.94, bytes.fromhex('b0 07 64')),
          (-0.92, bytes.fromhex('b0 0b 7f')), (-0.9, bytes.fromhex('b0 0a 40'))]
    for k, v in enumerate(vs):
        t = k * SLOT
        ev += [(t, bytes([0xb0, 0, v['msb']])), (t + 0.005, bytes([0xb0, 32, v['lsb']])), (t + 0.01, bytes([0xc0, v['program'] - 1]))]
        for j, key in enumerate(KEYS):
            on = t + 0.1 + 0.6 * j
            ev += [(on, bytes([0x90, key, 100])), (on + 0.5, bytes([0x80, key, 0])), (on + 0.505, bytes.fromhex('b0 78 00'))]
    return ev


def level(a, t):
    s, e = int((0.42 + t + 0.15) * M.SR), int((0.42 + t + 0.5) * M.SR)       # 刺激の 0 秒 = 録音の 0.42 秒 (MARK の 0.02 秒前から、刺激は MARK の 0.4 秒後)
    y = a[s:e]
    return float(10 * np.log10(np.mean(np.sum(y ** 2, 1)) + 1e-20))


if __name__ == '__main__':
    first = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    count = int(sys.argv[2]) if len(sys.argv) > 2 else len(VOICES)
    out = json.load(open(PATH)) if os.path.exists(PATH) else {}
    todo = [v for v in VOICES[first:first + count] if f"{v['msb']} {v['lsb']} {v['program']}" not in out]
    for b in range(0, len(todo), BATCH):
        vs = todo[b:b + BATCH]
        r = D.run(f'vlev_{first + b}', events(vs), len(vs) * SLOT + 0.5, setup_wait=2.0)
        for k, v in enumerate(vs):
            out[f"{v['msb']} {v['lsb']} {v['program']}"] = dict(name=v['name'], **{dev: [level(r[dev], k * SLOT + 0.1 + 0.6 * j) for j in range(len(KEYS))] for dev in r})
        json.dump(out, open(PATH, 'w'), indent=1, ensure_ascii=False)
        print(first + b, len(out), flush=True)
