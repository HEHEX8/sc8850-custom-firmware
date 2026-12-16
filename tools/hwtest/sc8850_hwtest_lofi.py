#!/usr/bin/env python3
"""Hardware test for the stuck tone heard on Build 0005 (2026-10-03): demo song 01 WALL FIVE MIX sent over DIN left
a saturated 2823 Hz tone (L = R, about -9 dBFS RMS) that started right after the song switched the insertion EFX to
Lo-Fi 1 (101.9 s) and never stopped. The emulator does not reproduce it.

The SMF repeats only that part: GS reset; the song's EFX SysEx at 101.911-101.941 s (Lo-Fi 1, Pre Filter 5,
Lo-Fi Type 6, Post Filter 5, sends 0x4c / 0x4c, part 10 EFX on); drums on part 10 for 6 s; 12 s of silence; GS reset;
5 s of silence. A stuck tone shows as sound in the silent parts.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_lofi.py local/hwtest/SC8850_LOFI1_STUCK.mid
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402

SONG_EFX = ['f0 41 10 42 12 40 03 00 01 72 4a f7', 'f0 41 10 42 12 40 03 03 05 35 f7',
            'f0 41 10 42 12 40 03 04 06 33 f7', 'f0 41 10 42 12 40 03 05 05 33 f7',
            'f0 41 10 42 12 40 03 13 4c 5e f7', 'f0 41 10 42 12 40 03 14 4c 5d f7',
            'f0 41 10 42 12 40 03 17 00 26 f7', 'f0 41 10 42 12 40 40 22 01 5d f7']


def events():
    ev = [(0.0, GS_RESET)]
    ev += [(1.0 + 0.01 * i, bytes.fromhex(m)) for i, m in enumerate(SONG_EFX)]
    t = 2.0
    while t < 8.0:
        for key, at in ((36, 0.0), (42, 0.125), (38, 0.25), (42, 0.375)):
            ev += [(t + at, bytes([0x99, key, 127])), (t + at + 0.1, bytes([0x89, key, 0]))]
        t += 0.5
    ev += [(20.0, GS_RESET), (25.0, bytes([0xb0, 0x07, 100]))]   # the last event marks the end
    return ev


if __name__ == '__main__':
    open(sys.argv[1], 'wb').write(smf(events(), 'SC-8850 Lo-Fi 1 stuck tone test'))
    print(sys.argv[1])
