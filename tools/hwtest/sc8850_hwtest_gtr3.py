#!/usr/bin/env python3
"""Hardware test for bug candidate #12 (GTR Multi 3 delay 448 ms longer than set): an SMF that plays
a woodblock through insertion EFX GTR Multi 1 and then GTR Multi 3 with identical settings
(compressor / wah, OD and chorus off, Dly Time 0, Dly Fb 0, Dly Mix 127). Expected on the firmware:
GTR Multi 1 = no echo; GTR Multi 3 = an echo about 450 ms after each hit.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_gtr3.py OUTDIR
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_efx_tables import gs  # noqa: E402

SETTINGS = ((4, 0), (11, 0), (16, 0), (18, 0), (19, 127), (20, 127), (17, 0))


def sx(line):
    return bytes.fromhex(line[5:])


def events():
    ev, t = [(0.0, GS_RESET)], 0.5
    ev += [(t, bytes.fromhex('b0 00 00')), (t + 0.02, bytes.fromhex('b0 20 00')), (t + 0.04, bytes.fromhex('c0 73')),
           (t + 0.06, bytes.fromhex('b0 5b 00')), (t + 0.08, bytes.fromhex('b0 5d 00')), (t + 0.1, sx(gs(0x404122, [1])))]
    t = 1.0
    for typ in (0x0400, 0x0402):
        ev.append((t, sx(gs(0x400300, [typ >> 8, typ & 0xff]))))
        t += 0.6
        for p, v in SETTINGS:
            ev.append((t, sx(gs(0x400303 + p - 1, [v]))))
            t += 0.05
        t += 0.5
        for _ in range(4):
            ev += [(t, bytes.fromhex('90 48 7f')), (t + 0.05, bytes.fromhex('80 48 00'))]
            t += 2.0
    return ev, t


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    ev, _ = events()
    open(os.path.join(out, 'SC8850_GTR_MULTI3_DELAY.mid'), 'wb').write(smf(ev, 'GTR Multi 1 vs 3, Dly Time 0'))


if __name__ == '__main__':
    main()
