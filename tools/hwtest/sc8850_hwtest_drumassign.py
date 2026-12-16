#!/usr/bin/env python3
"""Hardware test for bug candidate #27 (on a drum part, selecting the drum set again, even the same one, or resending
Use For Rhythm Part puts Assign Mode back to 1, so a saved Assign Mode does not survive User Settings LOAD / Startup =
User): an SMF for MIDI IN A / USB port A: part 10 (channel 10, Standard set) with Assign Mode 0 (SINGLE, 40 10 14 00);
in each phase a loud crash cymbal (49) and 0.3 s later a soft one on the same key, three times: as is, after
program change 1 on channel 10 (the same set again), after Assign Mode 0 is sent again; plus the measurement for a
recording of it.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_drumassign.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_drumassign.py measure REC.wav [REC2.wav ...]

With SINGLE the soft hit cuts the loud one, so the level 0.1-0.6 s after the soft hit is low; with Assign Mode 1
(LIMITED-MULTI) the loud tail goes on. Expected from the firmware (0x209f7e, run by the drum-set selection, writes
Assign Mode 1 unless the tone's flags say 0): phase 1 low, phase 2 high, phase 3 low.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_hwtest_revtime import load_wav  # noqa: E402

PHASES = ('as is (SINGLE)', 'after PC 1 on ch 10 (same set)', 'after Assign Mode 0 resent')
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
        print(f'  {PHASES[k // HITS]:32s} hit {k % HITS + 1}: {20 * np.log10(np.sqrt(np.mean(s ** 2)) + 1e-12):7.1f} dB')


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
