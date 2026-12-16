#!/usr/bin/env python3
"""Hardware test for bug candidate #26 (sending CHANNEL MSG RX PORT turns a part whose Rx channel is OFF back on at
channel 1 of that port): an SMF on MIDI IN A (port A) / USB port A: part 1 = Piano 1, three notes on channel 1 in
each phase: as is, after part 1's Rx channel is set OFF (40 11 02 10), and after CHANNEL MSG RX PORT of block 01
(part 1) is sent with its current value, port A (00 01 01 00); plus the measurement for a recording of it.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_rxport.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_rxport.py measure REC.wav [REC2.wav ...]

Expected from the firmware (0x20ed60: new byte = (old & 0x0F) + port x 16, which drops the OFF value 0x40): phase 1
sounds, phase 2 is silent, phase 3 sounds again although part 1 was never set back to a channel. Other parts stay off
channel 1 (they listen on channels 2-16), so phase 2 is silence.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_hwtest_revtime import load_wav  # noqa: E402

PHASES = ('as is', 'after Rx channel OFF', 'after Rx port A resent')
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
        print(f'  {PHASES[k // NOTES]:24s} note {k % NOTES + 1}: {20 * np.log10(np.sqrt(np.mean(s ** 2)) + 1e-12):7.1f} dB')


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
