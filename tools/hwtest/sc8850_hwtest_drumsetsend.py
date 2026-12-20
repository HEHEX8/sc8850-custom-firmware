#!/usr/bin/env python3
"""不具合候補 #28 (DRUM の画面で、ドラム・セットの番号の上で [DEC]+[INC] を押すと、ドラム・パートのセットでなく、パート A01 自身の
音色の番号を 40 11 00 (バンク、プログラム) として送る) の実機の試験: パート A01 を Detuned EP 2 (バンク 8、プログラム 6) に、
パート A10 を TR-808 (プログラム 26) にする SMF。MIDI IN A / USB ポート A へ鳴らす。その後は手で:
[EXIT] (パートの画面、どのパートでも)、[DRUM]、[VAR.] を 1 回 (カーソルをセットの番号 026 に)、[DEC]+[INC] を一緒に押し、
MIDI OUT (か USB) を MIDI モニターで記録する。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_drumsetsend.py OUTDIR

ファームから予想されるもの (0x289dba は SubNum を画面の項目の表 0x278414 から取る): F0 41 10 42 12 40 11 00 08 05 22 F7
(パート 1 = Detuned EP 2)。正しくは F0 41 10 42 12 40 10 00 00 19 17 F7 (パート 10 = TR-808)。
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
