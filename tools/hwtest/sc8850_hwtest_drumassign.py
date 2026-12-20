#!/usr/bin/env python3
"""バグ候補 #27 の実機の試験 (ドラムパートでドラムセットを選び直す (同じセットでも) か、Use For Rhythm Part を送り直すと
Assign Mode が 1 に戻るので、保存した Assign Mode が User Settings の LOAD / Startup = User で残らない)。MIDI IN A / USB の
ポート A 向けの SMF: パート 10 (チャンネル 10、Standard セット) を Assign Mode 0 (SINGLE、40 10 14 00) にする。
各段で、大きなクラッシュ・シンバル (49) と、0.3 秒後に同じキーで小さな 1 打を 3 回: そのまま、チャンネル 10 に
プログラム・チェンジ 1 (同じセットをもう一度) の後、Assign Mode 0 を送り直した後。それを録音したものの測り方も付ける。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_drumassign.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_drumassign.py measure REC.wav [REC2.wav ...]

SINGLE なら小さな打が大きな打を切るので、小さな打の 0.1-0.6 秒後の音量は低い。Assign Mode 1 (LIMITED-MULTI) なら大きな打の
余韻が続く。ファームから見込む結果 (0x209f7e はドラムセットを選ぶと走り、音色の旗が 0 と言わない限り Assign Mode 1 を書く):
段 1 は低い、段 2 は高い、段 3 は低い。
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_hwtest_revtime import load_wav  # noqa: E402

PHASES = ('そのまま (SINGLE)', 'ch 10 に PC 1 の後 (同じセット)', 'Assign Mode 0 を送り直した後')
HITS, GAP, START, SOFT = 3, 2.0, 2.0, 0.3


def sx(addr, v):
    b = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f, v]
    return bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + b + [(-sum(b)) & 0x7f, 0xF7])


def times():
    return [START + p * (HITS * GAP + 1.5) + k * GAP for p in range(len(PHASES)) for k in range(HITS)]


def events():
    ev = [(0.0, GS_RESET), (0.5, bytes.fromhex('b9 5b 00')), (0.55, bytes.fromhex('b9 5d 00')), (0.6, sx(0x401014, 0x00))]
    p2 = START + 1 * (HITS * GAP + 1.5)
    p3 = START + 2 * (HITS * GAP + 1.5)
    ev += [(p2 - 1.0, bytes.fromhex('c9 00')), (p3 - 1.0, sx(0x401014, 0x00))]
    for t in times():
        ev += [(t, bytes.fromhex('99 31 7f')), (t + 0.1, bytes.fromhex('89 31 00')),
               (t + SOFT, bytes.fromhex('99 31 10')), (t + SOFT + 0.1, bytes.fromhex('89 31 00'))]
    ev.append((times()[-1] + 3.0, GS_RESET))
    return ev


def measure(path):
    a, sr = load_wav(path)
    x = a.mean(axis=1)
    env = np.abs(x)
    first = int(np.argmax(env > env.max() * 0.05))
    t0 = times()[0]
    print(path.split('/')[-1])
    for k, t in enumerate(times()):
        i = first + int((t - t0 + SOFT + 0.1) * sr)
        s = x[i:i + int(0.5 * sr)]
        print(f'  {PHASES[k // HITS]:32s} 打 {k % HITS + 1}: {20 * np.log10(np.sqrt(np.mean(s ** 2)) + 1e-12):7.1f} dB')


def main():
    if sys.argv[1] == 'make':
        out = sys.argv[2]
        os.makedirs(out, exist_ok=True)
        open(os.path.join(out, 'SC8850_DRUM_ASSIGN.mid'), 'wb').write(smf(events(), 'Drum part Assign Mode vs set select'))
        print(f'{times()[-1] + 4:.0f} s')
    else:
        for p in sys.argv[2:]:
            measure(p)


if __name__ == '__main__':
    main()
