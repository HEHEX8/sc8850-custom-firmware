#!/usr/bin/env python3
"""Hardware test for bug candidate #28 (in the DRUM screen, [DEC]+[INC] on the drum set number sends part A01's own
tone number as 40 11 00 (bank, program) instead of the drum part's set): an SMF that puts part A01 on Detuned EP 2
(bank 8, program 6) and part A10 on TR-808 (program 26), to play into MIDI IN A / USB port A; then by hand:
[EXIT] (part screen, any part), [DRUM], [VAR.] once (cursor on the set number 026), [DEC]+[INC] together, with
MIDI OUT (or USB) recorded by a MIDI monitor.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_drumsetsend.py OUTDIR

Expected from the firmware (0x289dba takes the SubNum from the screen's item table 0x278414): F0 41 10 42 12 40 11 00 08 05 22 F7
(part 1 = Detuned EP 2). Correct would be F0 41 10 42 12 40 10 00 00 19 17 F7 (part 10 = TR-808).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    ev = [(0.0, GS_RESET), (0.5, bytes.fromhex('b0 00 08')), (0.55, bytes.fromhex('b0 20 00')), (0.6, bytes.fromhex('c0 05')),
          (0.7, bytes.fromhex('c9 19')), (1.0, bytes.fromhex('90 3c 40')), (1.5, bytes.fromhex('80 3c 00')),
          (2.0, bytes.fromhex('99 24 40')), (2.5, bytes.fromhex('89 24 00'))]
    open(os.path.join(out, 'SC8850_DRUM_SET_SEND.mid'), 'wb').write(smf(ev, 'Drum set individual send'))


if __name__ == '__main__':
    main()
