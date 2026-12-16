#!/usr/bin/env python3
"""Hardware demo of the XG extras (tools/custom/sc8850_xgextra.py, Build 0028): the XG parameters without a GS counterpart,
one per segment, so a build with the extras sounds different from Build 0027 and earlier.

  0-7 s    Velocity Limit 64-96 on part 1 (08 00 6D / 6E): piano notes at velocities 50, 80, 110, 50, 80, 110, 80, 80.
           Extras: only the velocity-80 notes sound (5 of 8). Without: all 8.
  8-14 s   Pitch EG on part 2 (08 01 69 = Initial Level +63, 6A = Attack Time 64): square lead notes. Extras: each note starts
           an octave up and slides down over ~0.45 s. Without: steady pitch.
  15-23 s  Drum setup 1 (part 10): kick 36 Filter Cutoff -56 then +63 (30 24 0B), snare 38 Pitch Fine +63 cents (30 26 01) and
           EG Attack +48 (30 26 0D). Extras: kick dull then bright, snare sharper and with a soft attack. Without: unchanged.
  24 s     GS reset.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_xgextra.py OUTDIR
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_hwtest_xgbugs import XG_ON, notes, xg  # noqa: E402

SEGMENTS = [(0.0, 7.0), (8.0, 14.0), (15.0, 23.0)]


def events():
    ev = [(0.0, XG_ON)]
    # 1: velocity limit 64-96 on part 1 (piano)
    ev += [(0.5, bytes([0xc0, 0])), (0.6, xg([0x08, 0x00, 0x6d], [0x40])), (0.65, xg([0x08, 0x00, 0x6e], [0x60]))]
    for i, v in enumerate((50, 80, 110, 50, 80, 110, 80, 80)):
        ev += notes(0, [60 + (i % 4) * 2], 1.0 + i * 0.7, 0, 0.5, v)
    # 2: pitch EG on part 2 (square lead): initial level +63 (an octave with the 12-semitone depth), attack time 64 (~0.45 s)
    ev += [(7.8, bytes([0xc1, 80])), (7.9, xg([0x08, 0x01, 0x69], [0x7f])), (7.95, xg([0x08, 0x01, 0x6a], [0x40]))]
    ev += notes(1, [60, 62, 64, 65, 67], 8.2, 1.1, 0.9, 100)
    ev += [(13.6, xg([0x08, 0x01, 0x69], [0x40]))]
    # 3: drum setup 1 (part 10): kick cutoff -56 then +63, snare pitch fine +63 cents and EG attack +48
    ev += [(14.8, xg([0x30, 0x24, 0x0b], [0x08]))]
    ev += notes(9, [36] * 4, 15.2, 0.5, 0.2, 110)
    ev += [(17.1, xg([0x30, 0x24, 0x0b], [0x7f]))]
    ev += notes(9, [36] * 4, 17.3, 0.5, 0.2, 110)
    ev += notes(9, [38] * 3, 19.4, 0.5, 0.2, 110)
    ev += [(20.8, xg([0x30, 0x26, 0x01], [0x7f])), (20.85, xg([0x30, 0x26, 0x0d], [0x70]))]
    ev += notes(9, [38] * 3, 21.0, 0.7, 0.5, 110)
    ev.append((24.0, GS_RESET))
    return ev


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    data = smf(events(), 'SC8850 XG EXTRA')
    open(os.path.join(out, 'SC8850_XG_EXTRA.mid'), 'wb').write(data)
    print('SC8850_XG_EXTRA.mid', len(data), 'bytes')


if __name__ == '__main__':
    main()
