#!/usr/bin/env python3
"""バグ候補 #16 (第 70 回) の実機の試験: USB のポート A に 1 秒あたり約 6000 を超える MIDI のメッセージがあると、ポート B の
音符は洪水が終わるまで待たされるか? (エミュ: 洪水の間はポート B の音符が 1 つも鳴らず、終わって約 1 秒後に
まとめて鳴る。エミュの USB のサブ MCU は振る舞いの模型にすぎないので、決めるのは実機。)

SC8850_USB_FLOOD.mid、SMF のポートのメタイベントつきのトラック 2 つ (SMF Capture Studio と local/bin/smfplay "SC-8850 Part" は、それを
Part A / Part B へ送る):
  ポート A (Part A、ch 1): 2.0 から 5.0 秒まで 1 秒あたり 8000 個のピッチベンド (24,000 個)、パート 1 は無音;
  ポート B (Part B、ch 1): 1.0 から 7.0 秒まで 0.25 秒ごとに短いウッドブロックの音符 (25 個)。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_usbflood.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_usbflood.py measure REC.wav     (それぞれの音符の SMF に対する遅れ)
"""
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401

DIV, TEMPO = 960, 500000                 # 1 秒あたり 1920 tick
RATE, FLOOD = 8000, (2.0, 5.0)
NOTES = [1.0 + 0.25 * i for i in range(25)]
GS_RESET = bytes.fromhex('f0 41 10 42 12 40 00 7f 00 41 f7')


def vlq(v):
    out = [v & 0x7f]
    v >>= 7
    while v:
        out.insert(0, 0x80 | (v & 0x7f))
        v >>= 7
    return bytes(out)


def track(events, port, name):
    """events: [(秒, バイト列)] -> 名前、ポートのメタイベント、時刻の順の事象を持つ MTrk。"""
    data = b'\x00\xff\x03' + vlq(len(name)) + name.encode() + b'\x00\xff\x21\x01' + bytes([port])
    last = 0
    for t, m in sorted(events, key=lambda e: e[0]):
        tick = int(round(t * DIV * 1e6 / TEMPO))
        data += vlq(tick - last)
        last = tick
        data += (b'\xf0' + vlq(len(m) - 1) + m[1:]) if m[0] == 0xf0 else m
    data += b'\x00\xff\x2f\x00'
    return b'MTrk' + struct.pack('>I', len(data)) + data


def make(out):
    a = [(0.0, GS_RESET), (0.5, bytes([0xb0, 7, 0]))]                        # パート A1: 音量 0 (ベンドは負荷だけ)
    n = int((FLOOD[1] - FLOOD[0]) * RATE)
    for i in range(n):
        v = 0x2000 + int(0x1000 * np.sin(i / 50))
        a.append((FLOOD[0] + i / RATE, bytes([0xe0, v & 0x7f, v >> 7])))
    b = [(0.5, bytes([0xc0, 115])), (0.55, bytes([0xb0, 7, 110]))]            # パート B1: Woodblock
    for t in NOTES:
        b += [(t, bytes([0x90, 76, 120])), (t + 0.08, bytes([0x80, 76, 0]))]
    b.append((8.0, bytes([0xb0, 123, 0])))
    tempo = b'\x00\xff\x51\x03' + TEMPO.to_bytes(3, 'big') + b'\x00\xff\x2f\x00'
    smf = b'MThd' + struct.pack('>IHHH', 6, 1, 3, DIV) + b'MTrk' + struct.pack('>I', len(tempo)) + tempo
    smf += track(a, 0, 'port A flood') + track(b, 1, 'port B notes')
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, 'SC8850_USB_FLOOD.mid')
    open(path, 'wb').write(smf)
    print(path, len(smf), 'bytes,', n, 'pitch bends')


def measure(path):
    from sc8850_hwtest_revtime import load_wav
    a, sr = load_wav(path)
    x = np.asarray(a, float)
    x = x.mean(axis=1) if x.ndim > 1 else x
    hop = int(0.002 * sr)
    m = len(x) // hop
    e = 20 * np.log10(np.sqrt((x[:m * hop].reshape(m, hop) ** 2).mean(axis=1)) + 1e-9)
    ons, i = [], 2
    while i < m:
        if e[i] > -60 and e[i] - e[i - 2] > 12:
            ons.append(i * hop / sr)
            i += int(0.1 * sr / hop)
        else:
            i += 1
    if not ons:
        print('音符が見つからない')
        return
    t0 = ons[0] - NOTES[0]                    # 最初の音符 (洪水の前) が時刻の原点を決める
    print(f'{path}: 立ち上がり {len(ons)} 個 (見込み {len(NOTES)} 個)')
    for k, t in enumerate(NOTES):
        got = [o - t0 for o in ons if abs(o - t0 - t) < 0.2 or (FLOOD[0] <= t <= FLOOD[1] and t - 0.01 < o - t0 < FLOOD[1] + 3)]
        late = (min(got, key=lambda o: abs(o - t)) - t) if got else None
        tag = 'flood' if FLOOD[0] <= t <= FLOOD[1] else ''
        print(f'  音符 {k + 1:2d} {t:5.2f} 秒 {tag:5s} -> ' + (f'{late * 1000:+7.1f} ms' if late is not None else 'なし'))
    print('  onsets:', ' '.join(f'{o - t0:.2f}' for o in ons))


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'make':
        make(sys.argv[2])
    elif len(sys.argv) > 2 and sys.argv[1] == 'measure':
        for p in sys.argv[2:]:
            measure(p)
    else:
        print(__doc__)
