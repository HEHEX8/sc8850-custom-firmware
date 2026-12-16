#!/usr/bin/env python3
"""Hardware checks that need the SC-8850's own MIDI output (round 70), through local/bin/sysexio (tools/hwtest/sysexio.swift:
sends to the module's USB "Part A" and prints what every SC-8850 source sends back, Roland DT1 decoded).

    local/venv/bin/python tools/hwtest/sc8850_hwtest_replies.py probe      does the module answer an RQ1, and on which port?
    local/venv/bin/python tools/hwtest/sc8850_hwtest_replies.py assign     #17 / #27: Assign Mode after Use For Rhythm Part / a drum set
    local/venv/bin/python tools/hwtest/sc8850_hwtest_replies.py panel      #28 / #29: listen 180 s while [DEC]+[INC] is pressed on the panel

assign, part 1 (40 11 14 / 15) and part 10 (40 10 14):
  1. Assign Mode of part 1 = 2 (FULL-MULTI), read it back                         -> 02
  2. Use For Rhythm Part of part 1 = OFF (40 11 15 00), read Assign Mode          -> stock 01 (#17), Build 0008 and later 02
  3. Assign Mode of part 10 = 2, then Program Change 0 on ch 10 (drum set), read  -> 01 or 00 (#27: the set selection resets it;
     no fix yet)
panel: put the module on the screens below and press [DEC] and [INC] together on each item (the module sends that item):
  #28 DRUM screen, cursor on Set: stock sends 40 11 00 (part A01's own tone: bank, program) instead of the drum part's set
  #29 EDIT ALL M.Tune (40 00 00, 4 bytes) and the U.INST tab's 8 items: the manual says they are sent, stock sends nothing
  (any other item, e.g. Part Level, as a control: it must appear)
"""
import os
import subprocess
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
TOOL = os.path.join(ROOT, 'local', 'bin', 'sysexio')
GS_RESET = 'F0 41 10 42 12 40 00 7F 00 41 F7'


def run(*args):
    if not os.path.exists(TOOL):
        subprocess.run(['swiftc', '-O', os.path.join(ROOT, 'tools', 'hwtest', 'sysexio.swift'), '-o', TOOL], check=True)
    subprocess.run([TOOL, 'Part A', *args])


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ''
    if what == 'probe':
        run('# RQ1 Master Volume (40 00 04): expect DT1 40 00 04 = 7F', 'rq1:400004:1',
            '# RQ1 part 1 Part Level (40 11 19): expect 64', 'rq1:401119:1', 'listen:2')
    elif what == 'assign':
        run('# GS reset', GS_RESET, 'wait:600',
            '# 1. part 1 Assign Mode = 2', 'dt1:401114:02', 'wait:200', 'rq1:401114:1', 'wait:300',
            '# 2. part 1 Use For Rhythm Part = OFF -> Assign Mode? (stock 01 = #17, fixed 02)', 'dt1:401115:00', 'wait:200', 'rq1:401114:1', 'wait:300',
            '# 3. part 10 Assign Mode = 2, Program Change on ch 10 -> Assign Mode? (#27: 01 / 00)', 'dt1:401014:02', 'wait:200',
            'C9 00', 'wait:300', 'rq1:401014:1', 'wait:300', '# GS reset', GS_RESET, 'listen:2')
    elif what == 'panel':
        print(__doc__.split('panel: ')[1])
        run('listen:180')
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
