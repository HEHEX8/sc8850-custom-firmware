#!/usr/bin/env python3
"""Hardware test for the XG-keep modification (tools/custom/sc8850_xgkeep.py) and the mode display (tools/custom/sc8850_modedisp.py):
an SMF that switches to the hidden XG mode once and then plays for 90 s without any further setup, so the panel
can be used while it plays.

XG System On at 0 s; from 1 s, part 1 Electric Piano chords every 2 s and part 2 with bank MSB 127 (an XG drum kit)
playing kick / snare / hat notes every 0.5 s. Part 2 tells the mode by ear: in XG it is a drum kit; after the stock
firmware's reset on a panel key (back to GS) part 2 is a plain Piano 1 playing the same keys. Part 10 is not used.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_xgkeep.py local/hwtest/SC8850_XG_KEEP.mid
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import smf  # noqa: E402

XG_ON = bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7')
LENGTH = 90.0


def events():
    ev = [(0.0, XG_ON),
          (0.8, bytes([0xc0, 4])),                                   # part 1: E.Piano 1
          (0.8, bytes([0xb1, 0, 127])), (0.8, bytes([0xb1, 32, 0])), (0.8, bytes([0xc1, 0]))]   # part 2: XG drum kit
    chords = [(60, 64, 67), (57, 60, 64), (53, 57, 60), (55, 59, 62)]
    t, i = 1.0, 0
    while t < LENGTH:
        for k in chords[i % 4]:
            ev += [(t, bytes([0x90, k, 80])), (t + 1.9, bytes([0x80, k, 0]))]
        for j in range(4):
            key = (36, 42, 38, 42)[j]
            ev += [(t + j * 0.5, bytes([0x91, key, 100])), (t + j * 0.5 + 0.2, bytes([0x81, key, 0]))]
        t += 2.0
        i += 1
    return ev


if __name__ == '__main__':
    open(sys.argv[1], 'wb').write(smf(events(), 'SC-8850 XG keep test'))
    print(sys.argv[1])
