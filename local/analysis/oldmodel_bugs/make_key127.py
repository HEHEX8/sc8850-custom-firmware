#!/usr/bin/env python3
"""不具合 #30 (鍵 127 + ボイスの奪い取りで固まる) を、DIN の速さで流せる形に絞った試験曲を作る。
SC-8850 以外 (03-SC-R5 / SC-88Pro など) で同じ仕組みの不具合があるかを見るため。

仕組み (SC-8850 の内蔵 ROM 0x66c4): パートの「今のノート」(鍵が最小) を離すと残りから選び直すが、鍵 127 は選べない。
残りが 127 だけだと、離したノードを指したままになり、ボイスの奪い取りの最終手段が解放済みのノードを殺して固まる。
そこで各ラウンドで、全チャンネルに「鍵 127 + 低い鍵」を押して低い鍵だけ離し、続けて和音でボイスを使い切って奪い取りを起こす。

    local/venv/bin/python local/analysis/oldmodel_bugs/make_key127.py OUT.mid [--key 127] [--rounds 40]

--key 126 にすると対照 (SC-8850 では固まらないはず)。1 tick = 1 ms、1 メッセージごとに 1 ms 空ける (DIN に収まる)。
"""
import argparse
import struct


def vlq(v):
    out = [v & 0x7f]
    v >>= 7
    while v:
        out.insert(0, 0x80 | (v & 0x7f))
        v >>= 7
    return bytes(out)


def build(key, rounds, chord, gap):
    evs, t = [], 0

    def put(b, dt=1):
        nonlocal t
        evs.append((t, bytes(b)))
        t += dt

    put([0xf0, 0x41, 0x10, 0x42, 0x12, 0x40, 0x00, 0x7f, 0x00, 0x41, 0xf7], 200)    # GS リセット
    for r in range(rounds):
        low = 36 + (r * 5) % 40
        # 全チャンネルで 鍵 key と 低い鍵 を押し、低い鍵 (今のノート) だけ離す
        for c in range(16):
            put([0x90 | c, key, 100])
            put([0x90 | c, low, 100])
        for c in range(16):
            put([0x80 | c, low, 0])
        # 和音でボイスを使い切る (16 ch × chord 音、鍵 127 は押したまま)
        notes = []
        for c in range(16):
            for i in range(chord):
                n = 48 + ((r * 7 + c * 3 + i * 4) % 36)
                put([0x90 | c, n, 90])
                notes.append((c, n))
        t += gap
        for c, n in notes:
            put([0x80 | c, n, 0])
        # 鍵 key も離す (次のラウンドで押し直す) のは半分のラウンドだけ: 押したままの所有も作る
        if r % 2:
            for c in range(16):
                put([0x80 | c, key, 0])
        t += gap
    for c in range(16):
        put([0xb0 | c, 0x7b, 0])
    return evs, t


def write(evs, end, path):
    body, last = bytearray(b'\x00\xff\x51\x03\x07\xa1\x20'), 0     # 500000 us / 四分音符、division 500 → 1 tick = 1 ms
    for t, b in evs:
        body += vlq(t - last)
        last = t
        if b[0] == 0xf0:
            body += b'\xf0' + vlq(len(b) - 1) + b[1:]
        else:
            body += b
    body += vlq(end + 500 - last) + b'\xff\x2f\x00'
    with open(path, 'wb') as f:
        f.write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 500) + b'MTrk' + struct.pack('>I', len(body)) + body)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--key', type=int, default=127)
    ap.add_argument('--rounds', type=int, default=40)
    ap.add_argument('--chord', type=int, default=6)
    ap.add_argument('--gap', type=int, default=60)
    a = ap.parse_args()
    evs, end = build(a.key, a.rounds, a.chord, a.gap)
    write(evs, end, a.out)
    print(f'{a.out}: {len(evs)} 通、{end / 1000:.1f} 秒')
