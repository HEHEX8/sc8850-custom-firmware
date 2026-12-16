#!/usr/bin/env python3
"""Hardware check of the level / count output (tools/custom/sc8850_meterout.py, round 93) at USB Part A.
  meter          a chord on parts A01-A04 (organ, velocity 127 / 100 / 64, piano 127), then 30 0E 00: the 64 levels
                 (the play screen's bars for parts 1-4 should match their heights)
  push [n] [s]   30 0E 00 n, listen s seconds, then 30 0E 00 00: meter messages a second (n = 2: 20, 1: 40)
  counts         30 0F 00: the USB 5 ms waits and the DIN Buffer Full alerts since power-on
    local/venv/bin/python tools/hwtest/sc8850_hwtest_meterout.py meter|push|counts [args]
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402

METER, COUNTS = 14, 15
GSR = bytes.fromhex('f04110421240007f0041f7')
CHORD = [bytes([0xc0 | c, p]) for c, p in ((0, 16), (1, 16), (2, 16), (3, 0))] + \
        [bytes([0x90 | c, 60, v]) for c, v in ((0, 127), (1, 100), (2, 64), (3, 127))]


def setup():
    """GS reset, a second for it to settle, then the chord (sent right after the reset, the module drops it)."""
    H.talk([GSR], listen=1.0)
    H.talk(CHORD, listen=0.3)


OFF = [bytes([0xb0 | c, 123, 0]) for c in range(4)]


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'meter'
    if cmd == 'meter':
        setup()
        rep = H.talk([H.dt1(METER)], listen=1.0)
        H.talk(OFF, listen=0.1)
        for c, p in rep:
            if c == METER:
                for port in range(4):
                    print('ABCD'[port], ' '.join(f'{v:3d}' for v in p[16 * port:16 * port + 16]))
    elif cmd == 'push':
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 2
        s = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0
        setup()
        rep = H.talk([H.dt1(METER, bytes([n]))], listen=s)
        H.talk(OFF + [H.dt1(METER, b'\x00')], listen=0.3)
        got = [p for c, p in rep if c == METER]
        print(f'n = {n}: {len(got)} meter messages in about {s:g} s ({len(got) / s:.1f} a second, expected {40 / n:.0f})')
    elif cmd == 'counts':
        for c, p in H.talk([H.dt1(COUNTS)], listen=1.0):  # CoreMIDI hands the first ~0.45 s of input over late
            if c == COUNTS:
                print(f'USB 5 ms waits {H.unsept(p[0:5])}, DIN Buffer Full alerts {H.unsept(p[5:10])}')
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
