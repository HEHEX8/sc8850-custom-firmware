#!/usr/bin/env python3
"""Test data for the real SC-8850: SMFs that reach the hidden DEBUG MAIN screen through firmware
bug #10 (docs/不具合候補.md), and one that puts the module back to GS afterwards.

    local/venv/bin/python tools/hwtest/sc8850_debug_entry.py OUTDIR

SC8850_DEBUG_ENTER.mid: XG System On, then part 1 (MIDI ch 1) CC0=126, CC32=0, PC 57 (0x38).
  The internal error popup "ERROR! The Parameter ID='00195' Is Over Range." appears when part A01
  is the part shown on the panel (MIDI IN-A or USB); [F4] ACCEPT -> DEBUG MAIN; [F1] -> PARAMETER INSPECTER;
  [EXIT] -> DEBUG MAIN; [F4] MAIN -> play screen.
SC8850_GS_RESET.mid: GS Reset (back to normal).
"""
import os
import struct
import sys

DIV = 480                 # ticks per quarter, tempo 120 -> 960 ticks per second
XG_ON = bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7')
GS_RESET = bytes.fromhex('f0 41 10 42 12 40 00 7f 00 41 f7')


def vlq(n):
    out = [n & 0x7f]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7f))
        n >>= 7
    return bytes(out)


def smf(events, name):
    """events: [(seconds, bytes)] -> format 0 SMF."""
    trk = b'\x00\xff\x03' + vlq(len(name)) + name.encode() + b'\x00\xff\x51\x03\x07\xa1\x20'
    t = 0
    for sec, m in sorted(events, key=lambda e: e[0]):
        tick = round(sec * 2 * DIV)
        trk += vlq(tick - t)
        t = tick
        trk += (b'\xf0' + vlq(len(m) - 1) + m[1:]) if m[0] == 0xf0 else m
    trk += vlq(DIV) + b'\xff\x2f\x00'
    return b'MThd' + struct.pack('>IHHH', 6, 0, 1, DIV) + b'MTrk' + struct.pack('>I', len(trk)) + trk


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    enter = [(0.0, XG_ON), (1.0, bytes.fromhex('b0 00 7e')), (1.05, bytes.fromhex('b0 20 00')), (1.1, bytes.fromhex('c0 38'))]
    open(os.path.join(out, 'SC8850_DEBUG_ENTER.mid'), 'wb').write(smf(enter, 'SC-8850 DEBUG ENTER (bug #10)'))
    open(os.path.join(out, 'SC8850_GS_RESET.mid'), 'wb').write(smf([(0.0, GS_RESET)], 'GS Reset'))


if __name__ == '__main__':
    main()
