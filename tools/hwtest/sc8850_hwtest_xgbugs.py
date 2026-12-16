#!/usr/bin/env python3
"""Hardware tests for the XG-mode firmware bugs of round 66 (docs/不具合候補.md #31-#34): five SMFs for MIDI IN A / USB
port A, each starting with XG System On and ending with a GS reset.

  SC8850_XG_BULK.mid     #31  part 1 multi-part bulk dump (08 00 00, 41 bytes: Strings, Note Shift +12, Reverb Send 127, Vibrato
                              Rate +32 / Depth 127, Cutoff -16) then chords; then the same Cutoff / Vibrato / Reverb as single writes
                              and chords again. Stock: the first chords are bright and without vibrato (the bulk is dropped after
                              Dry Level), only the second are dull with a fast deep vibrato; both are Strings an octave up. Fixed: both dull.
  SC8850_XG_DRUMEQ.mid   #32  Drum Setup 1 key 36 EQ Bass Gain 127 (30 24 20 7F) then kicks; Pitch Coarse back to 64 then kicks.
                              Stock: the first kicks are 59 semitones up (a click); fixed: all normal.
  SC8850_XG_PARTMODE.mid #33  part 10 Part Mode DRUMS1 (08 09 07 02), Drum Setup 1 key 36 Pitch Coarse 127, kicks; Pitch Coarse
                              back, Drum Setup 2 key 36 Pitch Coarse 127, kicks. Stock: first kicks normal, second high (the part
                              follows setup 2); fixed: first high, second normal.
  SC8850_XG_BANK.mid     #34  part 1 Bank MSB 127 alone (08 00 01 7F) then notes on channel 1; part 2 Program Number 0 alone
                              (08 01 03 00) then notes on channel 2. Stock (no fix): channel 1 stays piano (the MSB alone does
                              nothing), channel 2 becomes a drum kit (the buffered MSB 127 is applied to another part).
  SC8850_XG_WRAP.mid     #31  1500 part bulks (72 KB of SysEx, 30 s) then notes on channel 1. Stock: after about 1360 bulks the
                              firmware jumps to address 0 and the module stops responding (POWER CYCLE needed); fixed: the notes play.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_xgbugs.py OUTDIR
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402

XG_ON = bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7')
BULK = [0x02, 0, 0, 48, 0, 0, 1, 0, 0x4c, 0x08, 0x00, 0x64, 0x40, 0x40, 0x40, 0x00, 0x7f, 0x7f, 0x00, 0x7f, 0x00, 0x60, 0x7f, 0x40,
        0x30, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x0a, 0, 0, 0x40, 0x40, 0x40, 0x0a, 0, 0]
BULK_PLAIN = [0x02, 0, 0, 0, 0, 0, 1, 0, 0x40, 0x08, 0x00, 0x64, 0x40, 0x40, 0x40, 0x00, 0x7f, 0x7f, 0x00, 0x28, 0x00, 0x40, 0x40, 0x40,
              0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x0a, 0, 0, 0x40, 0x40, 0x40, 0x0a, 0, 0]
WRAP_N, WRAP_STEP = 1500, 0.02


def xg(addr, data):
    return bytes([0xF0, 0x43, 0x10, 0x4C] + list(addr) + list(data) + [0xF7])


def notes(ch, keys, t0, step, length, vel=100):
    ev = []
    for i, k in enumerate(keys):
        ks = k if isinstance(k, (list, tuple)) else [k]
        ev += [(t0 + i * step, bytes([0x90 | ch, x, vel])) for x in ks]
        ev += [(t0 + i * step + length, bytes([0x80 | ch, x, 0])) for x in ks]
    return ev


def bulk_test():
    chord = [[60, 64, 67]] * 3
    ev = [(0.0, XG_ON), (1.0, xg([0x08, 0x00, 0x00], BULK))] + notes(0, chord, 1.5, 0.9, 0.7)
    ev += [(5.0, xg([0x08, 0x00, 0x18], [0x30])), (5.1, xg([0x08, 0x00, 0x16], [0x7f])), (5.2, xg([0x08, 0x00, 0x15], [0x60])), (5.3, xg([0x08, 0x00, 0x13], [0x7f]))]
    ev += notes(0, chord, 5.5, 0.9, 0.7) + [(9.0, GS_RESET)]
    return ev


def drumeq_test():
    ev = [(0.0, XG_ON), (1.0, xg([0x30, 0x24, 0x20], [0x7f]))] + notes(9, [36] * 4, 1.5, 0.5, 0.2, 110)
    ev += [(3.5, xg([0x30, 0x24, 0x00], [0x40]))] + notes(9, [36] * 4, 4.0, 0.5, 0.2, 110) + [(7.0, GS_RESET)]
    return ev


def partmode_test():
    ev = [(0.0, XG_ON), (1.0, xg([0x08, 0x09, 0x07], [0x02])), (1.5, xg([0x30, 0x24, 0x00], [0x7f]))] + notes(9, [36] * 4, 2.0, 0.5, 0.2, 110)
    ev += [(4.0, xg([0x30, 0x24, 0x00], [0x40])), (4.1, xg([0x31, 0x24, 0x00], [0x7f]))] + notes(9, [36] * 4, 4.5, 0.5, 0.2, 110)
    ev += [(7.5, GS_RESET)]
    return ev


def bank_test():
    arp = [60, 64, 67, 72]
    ev = [(0.0, XG_ON), (1.0, xg([0x08, 0x00, 0x01], [0x7f]))] + notes(0, arp, 1.5, 0.4, 0.3)
    ev += [(4.0, xg([0x08, 0x01, 0x03], [0x00]))] + notes(1, arp, 4.5, 0.4, 0.3) + [(7.0, GS_RESET)]
    return ev


def wrap_test():
    ev = [(0.0, XG_ON)] + [(1.0 + i * WRAP_STEP, xg([0x08, 0x00, 0x00], BULK_PLAIN)) for i in range(WRAP_N)]
    t = 1.0 + WRAP_N * WRAP_STEP + 2.0
    ev += notes(0, [60, 64, 67, 72, 76], t, 1.0, 0.5) + [(t + 6.0, GS_RESET)]
    return ev


FILES = {'SC8850_XG_BULK.mid': (bulk_test, 'SC8850 XG BULK'), 'SC8850_XG_DRUMEQ.mid': (drumeq_test, 'SC8850 XG DRUMEQ'),
         'SC8850_XG_PARTMODE.mid': (partmode_test, 'SC8850 XG PARTMODE'), 'SC8850_XG_BANK.mid': (bank_test, 'SC8850 XG BANK'),
         'SC8850_XG_WRAP.mid': (wrap_test, 'SC8850 XG WRAP')}


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    for fn, (f, name) in FILES.items():
        data = smf(f(), name)
        open(os.path.join(out, fn), 'wb').write(data)
        print(fn, len(data), 'bytes')


if __name__ == '__main__':
    main()
