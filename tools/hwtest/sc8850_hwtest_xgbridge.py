#!/usr/bin/env python3
"""Hardware demo of the XG -> GS bridge (tools/custom/sc8850_xgbridge.py, Build 0026): an SMF that uses the XG effect
parameters the stock firmware ignores, one feature per segment, so a build with the bridge sounds different from one without.

  0-6 s    Variation = the XG default (Delay L,C,R, system): E.Piano staccato on ch 1 with Variation Send 127 and Return 96.
           Bridge: echoes from the system Delay. Without: dry.
  7-13 s   Variation Type FLANGER (system; LFO Freq 48, Depth 127, Feedback 112), Strings chord on ch 2 with Variation Send 127.
           Bridge: Stereo Flanger (EFX) on ch 2.
  14-20 s  Insertion Effect 1 = DISTORTION, Drive 96, Part 3: clean guitar power chords on ch 3. Bridge: distorted.
  21-26 s  Multi EQ Gain 1 +12 dB / Gain 5 -12 dB (-> system EQ Low / High Gain), brass chord on ch 4. Bridge: dull and bassy.
  27-31 s  Drum Setup 1 snare (key 38) Variation Send 127 and part 10 Variation Send 127: snare hits on ch 10. Bridge: echoes (system Delay).
  33 s     GS reset.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_xgbridge.py OUTDIR
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_hwtest_xgbugs import XG_ON, notes, xg  # noqa: E402

SEGMENTS = [(0.0, 6.0), (7.0, 13.0), (14.0, 20.0), (21.0, 26.0), (27.0, 31.0)]


def events():
    ev = [(0.0, XG_ON)]
    # 1: default variation (Delay L,C,R, system), E.Piano staccato with Variation Send
    ev += [(0.5, bytes([0xc0, 4])), (0.6, xg([0x08, 0x00, 0x14], [0x7f])), (0.7, xg([0x02, 0x01, 0x56], [0x60]))]
    ev += notes(0, [60, 67, 72, 64, 60, 67, 72, 64], 1.0, 0.6, 0.12)
    # 2: Variation = Flanger on strings (system connection: parts with Variation Send > 0)
    ev += [(6.8, xg([0x02, 0x01, 0x40], [0x43, 0x00])), (6.85, xg([0x02, 0x01, 0x42], [0x00, 0x30, 0x00, 0x7f, 0x00, 0x70])),   # LFO Freq, Depth, Feedback
           (6.9, bytes([0xc1, 48])), (6.95, xg([0x08, 0x01, 0x14], [0x7f]))]
    ev += notes(1, [[55, 62, 67, 71]], 7.2, 0, 5.3, 90)
    # 3: Insertion 1 = Distortion on a clean guitar, part 3
    ev += [(13.8, xg([0x03, 0x00, 0x00], [0x49, 0x00])), (13.85, xg([0x03, 0x00, 0x02], [0x60])), (13.9, xg([0x03, 0x00, 0x0c], [0x02])), (13.95, bytes([0xc2, 27]))]
    ev += notes(2, [[40, 47, 52], [43, 50, 55], [45, 52, 57], [40, 47, 52]], 14.2, 1.4, 1.2, 110)
    # 4: Multi EQ low +12 dB / high -12 dB on brass
    ev += [(20.8, bytes([0xc3, 61])), (20.9, xg([0x02, 0x40, 0x01], [0x4c])), (20.95, xg([0x02, 0x40, 0x11], [0x34]))]
    ev += notes(3, [[62, 66, 69, 74]], 21.2, 0, 4.5, 90)
    # 5: drum setup 1 snare Variation Send (-> Delay Send)
    ev += [(26.8, xg([0x30, 0x26, 0x07], [0x7f])), (26.85, xg([0x08, 0x09, 0x14], [0x7f])), (26.9, xg([0x02, 0x01, 0x56], [0x7f]))]   # the key's send is scaled by the part's; return 127
    ev += notes(9, [38] * 6, 27.2, 0.6, 0.1, 110)
    ev += [(32.0, xg([0x02, 0x40, 0x01], [0x40])), (32.05, xg([0x02, 0x40, 0x11], [0x40]))]
    ev.append((33.0, GS_RESET))
    return ev


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    data = smf(events(), 'SC8850 XG BRIDGE')
    open(os.path.join(out, 'SC8850_XG_BRIDGE.mid'), 'wb').write(data)
    print('SC8850_XG_BRIDGE.mid', len(data), 'bytes')


if __name__ == '__main__':
    main()
