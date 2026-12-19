#!/usr/bin/env python3
"""導入の動画の BGM: 自作の短いループ曲を SMF に書く (2026-12-16)。

    python3 local/analysis/install_video/bgm.py OUT.mid

GS、テンポ 92。Fmaj7 → Em7 → Dm7 → Cmaj7 (各 1 小節) を 4 周 (16 小節、約 42 秒)。
パート: 1 エレピ (EP 1)、2 ストリングス (パッド)、3 フレットレス・ベース、4 ベル系の主旋律 (2 周目から)、10 ドラム (ブラシ)。
"""
import struct
import sys

DIV, TEMPO = 480, 92
BAR = DIV * 4
CHORDS = [  # (ベースの音, 和音の音)
    (41, [53, 57, 60, 64]),     # Fmaj7
    (40, [52, 55, 59, 62]),     # Em7
    (38, [50, 53, 57, 60]),     # Dm7
    (36, [48, 52, 55, 59]),     # Cmaj7
]
# 主旋律 (小節ごとの (拍, 長さ拍, 音))。和音の音を中心にした自作の短い動き
MEL = [
    [(0, 1.5, 72), (1.5, 0.5, 74), (2, 2, 76)],
    [(0, 1, 74), (1, 1, 71), (2, 2, 67)],
    [(0, 1.5, 69), (1.5, 0.5, 72), (2, 1, 74), (3, 1, 72)],
    [(0, 3, 71), (3, 1, 67)],
]


def vlq(n):
    out = [n & 0x7f]
    n >>= 7
    while n:
        out.append(0x80 | (n & 0x7f))
        n >>= 7
    return bytes(reversed(out))


def main():
    ev = []                                          # (tick, 並び, バイト列)

    def note(ch, tick, length, key, vel):
        ev.append((tick, 1, bytes([0x90 | ch, key, vel])))
        ev.append((tick + length, 0, bytes([0x80 | ch, key, 0])))

    gs = bytes.fromhex('F041104212400 07F0041F7'.replace(' ', ''))
    ev.append((0, 0, b'\xf0' + vlq(len(gs) - 1) + gs[1:]))
    setup = [(0, 4, 90, 40, 60), (1, 48, 55, 64, 70), (2, 35, 100, 64, 20), (3, 11, 80, 76, 50), (9, 40, 85, 64, 40)]
    for ch, prog, vol, pan, rev in setup:            # (チャンネル, 音色, 音量, パン, リバーブ)
        ev += [(DIV, 2, bytes([0xc0 | ch, prog])), (DIV, 2, bytes([0xb0 | ch, 7, vol])),
               (DIV, 2, bytes([0xb0 | ch, 10, pan])), (DIV, 2, bytes([0xb0 | ch, 91, rev])), (DIV, 2, bytes([0xb0 | ch, 93, 30]))]
    start = BAR                                      # 1 小節目は準備
    for loop in range(4):
        for i, (bass, chord) in enumerate(CHORDS):
            b0 = start + (loop * 4 + i) * BAR
            for k, key in enumerate(chord):          # エレピ: 2 拍ずつ、少しずらして
                note(0, b0 + k * 20, DIV * 2 - 40, key, 70 - k * 4)
                note(0, b0 + DIV * 2 + k * 20, DIV * 2 - 40, key, 62 - k * 4)
            for key in chord[:3]:                    # ストリングス: 小節いっぱい
                note(1, b0, BAR - 10, key + 12, 48)
            note(2, b0, DIV * 2 - 30, bass, 90)      # ベース
            note(2, b0 + DIV * 2, DIV - 30, bass, 75)
            note(2, b0 + DIV * 3, DIV - 30, bass + 7, 70)
            for beat in range(4):                    # ドラム: ブラシ (スネア 38 のロール代わりに 40)、キック、ハイハット
                note(9, b0 + beat * DIV, 120, 42, 50 if beat % 2 else 60)
                note(9, b0 + beat * DIV + DIV // 2, 120, 42, 35)
            note(9, b0, 200, 36, 70)
            note(9, b0 + DIV * 2 + DIV // 2, 200, 36, 55)
            note(9, b0 + DIV, 200, 37, 45)
            note(9, b0 + DIV * 3, 200, 37, 50)
            if loop >= 1:                            # 主旋律は 2 周目から
                for bt, ln, key in MEL[i]:
                    note(3, b0 + int(bt * DIV), int(ln * DIV) - 30, key + (12 if loop == 3 else 0), 72)
    end = start + 16 * BAR
    ev.sort(key=lambda e: (e[0], e[1]))
    body, last = b'', 0
    body += vlq(0) + b'\xff\x51\x03' + struct.pack('>I', int(60e6 / TEMPO))[1:]
    for tick, _, data in ev:
        body += vlq(tick - last) + data
        last = tick
    body += vlq(end - last + DIV * 2) + b'\xff\x2f\x00'
    smf = b'MThd' + struct.pack('>IHHH', 6, 0, 1, DIV) + b'MTrk' + struct.pack('>I', len(body)) + body
    open(sys.argv[1], 'wb').write(smf)
    print(f'{(end + DIV * 2) / DIV * 60 / TEMPO:.1f} 秒')


if __name__ == '__main__':
    main()
