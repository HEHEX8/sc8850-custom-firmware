#!/usr/bin/env python3
"""バグ候補 #26 (CHANNEL MSG RX PORT を送ると、受信チャンネルが OFF のパートが、そのポートのチャンネル 1 で
また入る) の実機の試験: MIDI IN A (ポート A) / USB のポート A への SMF。パート 1 = Piano 1、各段階でチャンネル 1 に音符 3 つ:
そのまま、パート 1 の受信チャンネルを OFF にした後 (40 11 02 10)、ブロック 01 (パート 1) の CHANNEL MSG RX PORT を
今の値、ポート A (00 01 01 00) で送った後。それに、その録音の測り。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_rxport.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_rxport.py measure REC.wav [REC2.wav ...]

ファームからの見込み (0x20ed60: 新しいバイト = (古い値 & 0x0F) + ポート x 16。これで OFF の値 0x40 が落ちる): 段階 1 は
鳴り、段階 2 は無音、段階 3 は、パート 1 をチャンネルに戻していないのにまた鳴る。ほかのパートはチャンネル 1 を
聞かない (チャンネル 2-16 を聞く) ので、段階 2 は無音になる。
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_hwtest_revtime import load_wav  # noqa: E402

PHASES = ('そのまま', '受信チャンネル OFF の後', '受信ポート A を送り直した後')
NOTES, GAP, START = 3, 1.0, 2.0


def sx(addr, v):
    b = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f, v]
    return bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + b + [(-sum(b)) & 0x7f, 0xF7])


def times():
    return [START + p * (NOTES * GAP + 1.5) + k * GAP for p in range(len(PHASES)) for k in range(NOTES)]


def events():
    ev = [(0.0, GS_RESET), (0.5, bytes.fromhex('b0 00 00')), (0.55, bytes.fromhex('b0 20 00')), (0.6, bytes.fromhex('c0 00')),
          (0.65, bytes.fromhex('b0 5b 00')), (0.7, bytes.fromhex('b0 5d 00'))]
    p2 = START + 1 * (NOTES * GAP + 1.5)
    p3 = START + 2 * (NOTES * GAP + 1.5)
    ev += [(p2 - 1.0, sx(0x401102, 0x10)), (p3 - 1.0, sx(0x000101, 0x00))]
    for t in times():
        ev += [(t, bytes.fromhex('90 3c 64')), (t + 0.5, bytes.fromhex('80 3c 00'))]
    ev.append((times()[-1] + 2.0, GS_RESET))
    return ev


def measure(path):
    a, sr = load_wav(path)
    x = a.mean(axis=1)
    env = np.abs(x)
    first = int(np.argmax(env > env.max() * 0.05))
    t0 = times()[0]
    print(path.split('/')[-1])
    for k, t in enumerate(times()):
        i = first + int((t - t0) * sr)
        s = x[i:i + int(0.5 * sr)]
        print(f'  {PHASES[k // NOTES]:24s} 音符 {k % NOTES + 1}: {20 * np.log10(np.sqrt(np.mean(s ** 2)) + 1e-12):7.1f} dB')


def main():
    if sys.argv[1] == 'make':
        out = sys.argv[2]
        os.makedirs(out, exist_ok=True)
        open(os.path.join(out, 'SC8850_RX_PORT.mid'), 'wb').write(smf(events(), 'Rx channel OFF vs Rx port'))
        print(f'{times()[-1] + 3:.0f} s')
    else:
        for p in sys.argv[2:]:
            measure(p)


if __name__ == '__main__':
    main()
