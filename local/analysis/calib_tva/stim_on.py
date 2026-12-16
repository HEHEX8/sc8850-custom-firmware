#!/usr/bin/env python3
"""ノート・オンの処理の遅れを、鳴っているボイスの有無で比べる刺激 (第 117 回)。
ch1 (左) の Sine Wave 鍵 60 を t に鳴らし (基準)、t+1.0 に ch2 (右) の Sine Wave 鍵 72 を鳴らす (目印)。
  hold: 左は t+1.3 まで鳴らし続ける (目印のとき 1 ボイス鳴っている)
  free: 左は t+0.5 に離す (目印のときはどのボイスも消えている)
  hold4: 左に 4 音 (鍵 60 64 67 71、基準は最初の 1 音) を鳴らし続ける
を交互に 8 回ずつ。右の頭 − 左の頭 − 32000 (標本) が、目印と基準のノート・オンの遅れの差。"""
import json, struct, sys
def vlq(v):
    b = [v & 0x7f]; v >>= 7
    while v: b.insert(0, (v & 0x7f) | 0x80); v >>= 7
    return bytes(b)
TPQ = 4800; ev = []; seq = 0
def at(sec, data):
    global seq; ev.append((int(round(sec * TPQ * 2)), seq, bytes(data))); seq += 1
gs = [0x41, 0x10, 0x42, 0x12, 0x40, 0x00, 0x7f, 0x00, 0x41, 0xf7]
at(0.0, [0xf0, len(gs)] + gs)
for c in range(16): at(0.0, [0xb0 | c, 123, 0]); at(0.0, [0xb0 | c, 120, 0])
for c, pan in ((0, 0), (1, 127)):
    at(1.0, [0xb0 | c, 0, 8]); at(1.0, [0xb0 | c, 32, 0]); at(1.01, [0xc0 | c, 80])
    at(1.02, [0xb0 | c, 91, 0]); at(1.02, [0xb0 | c, 93, 0]); at(1.02, [0xb0 | c, 7, 100]); at(1.02, [0xb0 | c, 10, pan])
t = 1.5; trials = []
for i in range(24):
    kind = ('hold', 'free', 'hold4')[i % 3]
    keys = [60, 64, 67, 71] if kind == 'hold4' else [60]
    for k in keys: at(t, [0x90, k, 100])
    rel = t + (0.5 if kind == 'free' else 1.3)
    for k in keys: at(rel, [0x80, k, 0])
    at(t + 1.0, [0x91, 72, 100]); at(t + 1.3, [0x81, 72, 0])
    trials.append({'on': t, 'kind': kind}); t += 1.8
at(t, [0xb0, 121, 0])
ev.sort(key=lambda e: (e[0], e[1]))
trk = b''; last = 0
for tk, _, d in ev: trk += vlq(tk - last) + d; last = tk
trk += b'\x00\xff\x2f\x00'
open(sys.argv[1], 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, TPQ) + b'MTrk' + struct.pack('>I', len(trk)) + trk)
json.dump({'trials': trials, 'end': t}, open(sys.argv[1] + '.json', 'w'), indent=1)
print('長さ', round(t, 1))
