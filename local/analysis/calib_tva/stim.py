#!/usr/bin/env python3
"""実機とエミュの TVA (発音の頭・離鍵の尾) を比べる刺激の SMF を作る (第 117 回、2026-12-15、実機を基準の校正)。
GS リセット → リバーブ・コーラス 0 → 音色ごとに 鍵 60 を ベロシティー 100 / 30 で 1.0 s 押して離し、3.0 s 空ける。
音の一覧 (秒、音色、ベロシティー) を stim.json に書く。"""
import json, struct, sys
TPQ = 480   # 120 BPM: 1 拍 0.5 s、1 秒 = 960 tick
TONES = [('Piano1', 0, 0), ('Strings', 48, 0), ('SineWave', 80, 8)]   # (名前, PC-1, CC0)
VELS = [100, 30]
def vlq(v):
    b = [v & 0x7f]; v >>= 7
    while v: b.insert(0, (v & 0x7f) | 0x80); v >>= 7
    return bytes(b)
ev = []
def at(sec, data): ev.append((int(round(sec * 960)), bytes(data)))
# SMF の SysEx は F0 <長さ> <F0 の後ろから F7 まで> (長さを書き忘れると後ろの命令が読み飛ばされる)
gs = [0x41, 0x10, 0x42, 0x12, 0x40, 0x00, 0x7f, 0x00, 0x41, 0xf7]
at(0.0, [0xf0, len(gs)] + gs)
for c in range(16): at(0.0, [0xb0 | c, 123, 0]); at(0.0, [0xb0 | c, 120, 0])   # 前の鳴りっぱなしを止める
t = 1.0; notes = []
for name, pc, cc0 in TONES:
    at(t, [0xb0, 0, cc0]); at(t, [0xb0, 32, 0]); at(t + 0.01, [0xc0, pc])
    at(t + 0.02, [0xb0, 91, 0]); at(t + 0.02, [0xb0, 93, 0]); at(t + 0.02, [0xb0, 7, 100]); at(t + 0.02, [0xb0, 10, 64])
    t += 0.5
    for v in VELS:
        at(t, [0x90, 60, v]); at(t + 1.0, [0x80, 60, 0])
        notes.append({'on': t, 'off': t + 1.0, 'tone': name, 'vel': v})
        t += 4.0
at(t, [0xb0, 121, 0])
ev.sort(key=lambda e: e[0])
trk = b''; last = 0
for tk, d in ev: trk += vlq(tk - last) + d; last = tk
trk += b'\x00\xff\x2f\x00'
open(sys.argv[1], 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, TPQ) + b'MTrk' + struct.pack('>I', len(trk)) + trk)
json.dump({'notes': notes, 'end': t}, open(sys.argv[1] + '.json', 'w'), indent=1, ensure_ascii=False)
print('長さ', t, '秒、音', len(notes))
