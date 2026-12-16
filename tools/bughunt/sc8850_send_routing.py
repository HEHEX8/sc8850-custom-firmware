#!/usr/bin/env python3
"""ボイスの送り 4 本 (XP の 0x3a00-0x3b80) の行き先と、コーラス / ディレイの片方落ち (不具合候補 #41) をエミュで確かめる。

    local/venv/bin/python tools/bughunt/sc8850_send_routing.py

1. 送り先: ポート A〜D のパート 1 / 10 / 16 と、ポート C のパート 1 の送り量を変えたときの 4 本目のセル
2. 出力: ポート A / ポート C / ドラム (楽器のコーラス・ディレイ量 127) で、ディレイがあるときにコーラス 127 と 0 の出力が一致するか
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

SR = 32000


def cells():
    s = X.Script()
    s.reset()
    s.writes(True)

    def case(port, ch, key, ccs, label):
        for q in range(4):                          # 前の音の余韻を全ポートで止める
            for c in (0, 15):
                s.lines.append(f'midip {q} {0xb0 | c:02x} 78 00')
        for n, v in [(91, 0), (93, 0), (94, 0)] + ccs:
            s.lines.append(f'midip {port} {0xb0 | ch:02x} {n:02x} {v:02x}')
        s.wait(0.6)
        s.mark(label)
        s.lines.append(f'midip {port} {0x90 | ch:02x} {key:02x} 64')
        s.wait(0.05)
        s.mark(label + ' off')
        s.lines.append(f'midip {port} {0x80 | ch:02x} {key:02x} 00')
        s.wait(0.3)
        s.mark(label + ' end')

    for port in range(4):
        for ch in (0, 15):
            case(port, ch, 60, [], f'ポート{"ABCD"[port]} パート{ch + 1}')
    for lab, ccs in [('cho127', [(93, 127)]), ('dly64', [(94, 64)]), ('cho127 dly64', [(93, 127), (94, 64)])]:
        case(2, 0, 60, ccs, f'ポートC パート1 {lab}')
    segs, _ = X.run(s)
    for label, seg in segs.items():
        on = seg['on']
        # 発音直後 20 ms に 0x3900 (ボイスの始動) を書かれた枠を、新しく鳴ったボイスとみる
        new = {(c, v) for t, c, b, v, val in seg['writes'] if b == 0x3900 and on <= t < on + 640}
        mix = {(c, v, b - 0x3a00): val for t, c, b, v, val in seg['writes']
               if 0x3a00 <= b <= 0x3a03 and on <= t < on + 640 and (c, v) in new}
        out = sorted({f'{mix[(c, v, 3)] & 0x3f:02x}:{mix[(c, v, 3)] >> 6}' for c, v in new if (c, v, 3) in mix})
        print(f'{label:24s} 4 本目 (セル:レベル) {out}')


def render(port, ch, key, cho, dly, drum_nrpn=()):
    s = X.Script()
    s.reset()
    s.midi(X.gs([0x40, 0x01, 0x3A], [0x7F]))   # Chorus Level (normalize_state が 0 にしている)
    s.midi(X.gs([0x40, 0x01, 0x58], [0x7F]))   # Delay Level
    p = lambda *b: s.lines.append(f'midip {port} ' + ' '.join(f'{x:02x}' for x in b))
    for msb, v in drum_nrpn:
        for n, x in [(99, msb), (98, key), (6, v)]:
            p(0xB0 | ch, n, x)
    for n, v in [(91, 0), (93, cho), (94, dly), (7, 100)]:
        p(0xB0 | ch, n, v)
    s.wait(0.5)
    s.lines.append('audio')
    p(0x90 | ch, key, 100)
    s.wait(0.3)
    p(0x80 | ch, key, 0)
    s.wait(1.5)
    _, a = X.run(s, audio=True)
    return a[:int(1.8 * SR)].astype(np.float64)


def db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)


def outputs():
    for nm, port, ch, key, nrpn in [('ポートA パート1', 0, 0, 60, ()), ('ポートC パート1', 2, 0, 60, ()),
                                    ('ドラム 鍵38 (楽器 cho/dly 127)', 0, 9, 38, ((0x1E, 127), (0x1F, 127)))]:
        a, b = render(port, ch, key, 127, 64, nrpn), render(port, ch, key, 0, 64, nrpn)
        c, d = render(port, ch, key, 127, 0, nrpn), render(port, ch, key, 0, 0, nrpn)
        print(f'{nm:28s} コーラスの効き: ディレイ 64 のとき {db(a - b):7.1f} dB / ディレイ 0 のとき {db(c - d):7.1f} dB')


if __name__ == '__main__':
    cells()
    outputs()
