#!/usr/bin/env python3
"""Hardware test for bug candidate #20 (changing the GS Delay time silently zeroes the Chorus
Feedback coefficient): an SMF that turns the system Chorus into a fixed comb (Rate 0, Depth 0,
Delay 127, Feedback 127, Level 127, no sends onward) and plays a woodblock into it three times in
each of three phases: as set up, after a Delay Time Center change (40 01 52), and after sending
Chorus Feedback 126 then 127 (40 01 3B; sending 127 alone does not help, the firmware skips an
unchanged value); plus the measurement for a recording of it.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_chofb.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_chofb.py measure REC.wav [REC2.wav ...]

Expected from the firmware (the delay reconfiguration 0x25c764 writes 0 to XP chip 0 CRAM 0x97 and
the restore steps never rewrite it): phase 1 and 3 ring with a train of chorus echoes, phase 2
has the dry hit and a single echo. The measurement prints the energy after the first echo
relative to the hit for every hit.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_efx_tables import gs  # noqa: E402
from sc8850_hwtest_revtime import load_wav  # noqa: E402

HITS, GAP, START = 3, 2.0, 3.0
PHASES = ('as set up', 'after Delay Time change', 'after Chorus Feedback 126 -> 127')


def sx(line):
    return bytes.fromhex(line[5:])


def hit_times():
    out = []
    for p in range(len(PHASES)):
        base = START + p * (HITS * GAP + 2.0)
        out += [base + k * GAP for k in range(HITS)]
    return out


def events():
    ev = [(0.0, GS_RESET)]
    t = 0.5

    def at(msg):
        nonlocal t
        ev.append((t, msg))
        t += 0.05
    for m in ('b0 00 00', 'b0 20 00', 'c0 73', 'b0 5b 00', 'b0 5d 7f', 'b0 5e 00', 'b0 07 64'):
        at(bytes.fromhex(m))
    # Chorus: Pre-LPF 0, Level 127, Feedback 127, Delay 127, Rate 0, Depth 0, to Reverb 0, to Delay 0
    for a, v in ((0x400139, 0), (0x40013a, 127), (0x40013b, 127), (0x40013c, 127), (0x40013d, 0), (0x40013e, 0),
                 (0x40013f, 0), (0x400140, 0)):
        at(sx(gs(a, [v])))
    times = hit_times()
    p2 = START + 1 * (HITS * GAP + 2.0)
    p3 = START + 2 * (HITS * GAP + 2.0)
    ev.append((p2 - 1.5, sx(gs(0x400152, [40]))))           # Delay Time Center 97 -> 40 (nothing is sent to the delay)
    ev.append((p3 - 1.6, sx(gs(0x40013b, [126]))))          # Chorus Feedback again: the same value is ignored (no change),
    ev.append((p3 - 1.5, sx(gs(0x40013b, [127]))))          # so step through 126 to make the firmware rewrite it
    for s in times:
        ev += [(s, bytes.fromhex('90 4c 7f')), (s + 0.05, bytes.fromhex('80 4c 00'))]
    return ev


def measure(path):
    a, sr = load_wav(path)
    x = a.mean(axis=1)
    env = np.abs(x)
    first = int(np.argmax(env > env.max() * 0.2))
    t0 = hit_times()[0]
    print(path.split('/')[-1])
    for k, s in enumerate(hit_times()):
        i = first + int((s - t0) * sr)
        seg = x[i:i + int(1.5 * sr)]
        hitE = np.sum(seg[:int(0.03 * sr)] ** 2)
        tail = np.sum(seg[int(0.10 * sr):] ** 2)              # after the dry hit and the first echo (chorus delay ~ 40 ms)
        print(f'  {PHASES[k // HITS]:30s} hit {k % HITS + 1}: tail / hit {10 * np.log10(tail / hitE + 1e-12):6.1f} dB')


def main():
    if sys.argv[1] == 'make':
        out = sys.argv[2]
        os.makedirs(out, exist_ok=True)
        open(os.path.join(out, 'SC8850_CHORUS_FB.mid'), 'wb').write(smf(events(), 'Chorus Feedback vs Delay Time'))
        print(f'{hit_times()[-1] + 3:.0f} s')
    else:
        for p in sys.argv[2:]:
            measure(p)


if __name__ == '__main__':
    main()
