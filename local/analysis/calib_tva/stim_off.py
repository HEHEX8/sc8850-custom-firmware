#!/usr/bin/env python3
"""離鍵の処理の遅れを測る刺激 (第 117 回)。ch1 (左に振る) の Sine Wave 鍵 60 を 1 s 押して離し、離す瞬間と同じ tick に ch2 (右に振る) の
Sine Wave 鍵 72 を鳴らす (目印)。左の減り始めと右の鳴り始めの差を、実機とエミュで比べる。
順番 A: 離鍵 → 目印、B: 目印 → 離鍵 を交互に。
引数 2 つ目に --sweep を付けると、離鍵 (と目印) を試行ごとに 0.5 ms ずつ遅らせる (40 回、0〜19.5 ms)。音の一覧を .json に書く。
TPQ 4800 (120 BPM で 1 tick = 0.104 ms)。"""
import json, struct, sys
def vlq(v):
    b = [v & 0x7f]; v >>= 7
    while v: b.insert(0, (v & 0x7f) | 0x80); v >>= 7
    return bytes(b)
ev = []; seq = 0
SWEEP = '--sweep' in sys.argv
TPQ = 4800
def at(sec, data):
    global seq; ev.append((int(round(sec * TPQ * 2)), seq, bytes(data))); seq += 1
gs = [0x41, 0x10, 0x42, 0x12, 0x40, 0x00, 0x7f, 0x00, 0x41, 0xf7]
at(0.0, [0xf0, len(gs)] + gs)
for c in range(16): at(0.0, [0xb0 | c, 123, 0]); at(0.0, [0xb0 | c, 120, 0])
for c, pan in ((0, 0), (1, 127)):
    at(1.0, [0xb0 | c, 0, 8]); at(1.0, [0xb0 | c, 32, 0]); at(1.01, [0xc0 | c, 80])
    at(1.02, [0xb0 | c, 91, 0]); at(1.02, [0xb0 | c, 93, 0]); at(1.02, [0xb0 | c, 7, 100]); at(1.02, [0xb0 | c, 10, pan])
t = 1.5; trials = []
for i in range(40 if SWEEP else 16):
    order = 'AB'[i % 2]
    d = (i * 0.0005) if SWEEP else 0.0
    at(t, [0x90, 60, 100])
    if order == 'A': at(t + 1.0 + d, [0x80, 60, 0]); at(t + 1.0 + d, [0x91, 72, 100])
    else: at(t + 1.0 + d, [0x91, 72, 100]); at(t + 1.0 + d, [0x80, 60, 0])
    at(t + 1.3, [0x81, 72, 0])
    trials.append({'on': t, 'off': t + 1.0 + d, 'order': order, 'd': d}); t += 1.8
at(t, [0xb0, 121, 0])
ev.sort(key=lambda e: (e[0], e[1]))
trk = b''; last = 0
for tk, _, d in ev: trk += vlq(tk - last) + d; last = tk
trk += b'\x00\xff\x2f\x00'
open(sys.argv[1], 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, TPQ) + b'MTrk' + struct.pack('>I', len(trk)) + trk)
json.dump({'trials': trials, 'end': t}, open(sys.argv[1] + '.json', 'w'), indent=1)
print('長さ', t)
