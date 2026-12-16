#!/usr/bin/env python3
"""和音の大きさごとのノート・オンの遅れ (第 117 回)。
t に ch2 (右) の Sine Wave 鍵 72 を鳴らす (基準、t+0.5 に離す)。t+1.0 に ch3 (音量 0、聞こえない) へ N 音の和音を送り、
同じ tick の最後に ch1 (左) の Sine Wave 鍵 60 を鳴らす (目印)。左の頭 − 右の頭 − 32000 (標本) が、塊 N 音のあとの目印の遅れ。
--hold なら、ch4 (音量 0) に 8 音を前もって鳴らし続け、ボイスが鳴っている状態で測る。
N = 0 1 2 3 4 6 8 12 16 24 32 48 を 3 回ずつ (順番は混ぜる)。"""
import json, random, struct, sys
def vlq(v):
    b = [v & 0x7f]; v >>= 7
    while v: b.insert(0, (v & 0x7f) | 0x80); v >>= 7
    return bytes(b)
HOLD = '--hold' in sys.argv
TPQ = 4800; ev = []; seq = 0
def at(sec, data):
    global seq; ev.append((int(round(sec * TPQ * 2)), seq, bytes(data))); seq += 1
gs = [0x41, 0x10, 0x42, 0x12, 0x40, 0x00, 0x7f, 0x00, 0x41, 0xf7]
at(0.0, [0xf0, len(gs)] + gs)
for c in range(16): at(0.0, [0xb0 | c, 123, 0]); at(0.0, [0xb0 | c, 120, 0])
for c, pan, vol in ((0, 0, 100), (1, 127, 100), (2, 64, 0), (3, 64, 0)):
    at(1.0, [0xb0 | c, 0, 8 if c < 2 else 0]); at(1.0, [0xb0 | c, 32, 0]); at(1.01, [0xc0 | c, 80 if c < 2 else 48])
    at(1.02, [0xb0 | c, 91, 0]); at(1.02, [0xb0 | c, 93, 0]); at(1.02, [0xb0 | c, 7, vol]); at(1.02, [0xb0 | c, 10, pan])
if HOLD:
    for k in range(8): at(1.3, [0x93, 40 + k, 100])
NS = [0, 1, 2, 3, 4, 6, 8, 12, 16, 24, 32, 48] * 3
random.Random(1).shuffle(NS)
t = 1.5; trials = []
for n in NS:
    at(t, [0x91, 72, 100]); at(t + 0.5, [0x81, 72, 0])
    for k in range(n): at(t + 1.0, [0x92, 50 + k, 100])
    at(t + 1.0, [0x90, 60, 100])
    at(t + 1.3, [0x80, 60, 0])
    for k in range(n): at(t + 1.3, [0x82, 50 + k, 0])
    trials.append({'on': t, 'n': n}); t += 1.8
at(t, [0xb0, 121, 0])
ev.sort(key=lambda e: (e[0], e[1]))
trk = b''; last = 0
for tk, _, d in ev: trk += vlq(tk - last) + d; last = tk
trk += b'\x00\xff\x2f\x00'
open(sys.argv[1], 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, TPQ) + b'MTrk' + struct.pack('>I', len(trk)) + trk)
json.dump({'trials': trials, 'end': t}, open(sys.argv[1] + '.json', 'w'), indent=1)
print('長さ', round(t, 1))
