#!/usr/bin/env python3
"""曲を最後まで流したあと、パートごとの音色の項目 (+0x216) とドラム・セットアップのキットを読む。

    local/venv/bin/python local/analysis/xg_railgun/parts.py SONG.mid
"""
import os
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'tools'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_xgdata_check as C  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from render import SETS  # noqa: E402

PART_BASE, PART_SIZE = 0x103b674, 0x450
PMAP = [1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 10, 11, 12, 13, 14, 15]
SETUP, SSIZE = 0x104d79c, 0x50c


def names(img):
    def nm(e):
        if e < 0x4000:
            return img[0x100 + 0x100 * e:0x10c + 0x100 * e].decode('latin1').strip()
        if e < 0x6000:
            k = e & 0xfff
            return img[0xa5100 + 0x1e8 * k:0xa5100 + 0x1e8 * k + 12].decode('latin1').strip()
        return hex(e)
    return nm


def main():
    smf = sys.argv[1]
    s = S.script(smf, 0.5)
    lines = list(s.lines)
    for nn in range(16):
        p = PART_BASE + PMAP[nn] * PART_SIZE
        lines += [f'peek16 {p + 0x216:x}', f'peek16 {p + 0x39c:x}', f'peek16 {p + 0x414:x}', f'peek16 {p + 0xe:x}']
    for k in range(8):
        lines += [f'peek16 {SETUP + SSIZE * k + 2 * key:x}' for key in range(24, 88)]
    res = {}
    for name, (data, prog) in SETS.items():
        if name not in ('stock', 'b105xg2'):
            continue
        roms = C.romdir(data, prog)
        p = subprocess.run([X.DRIVER, roms, X.WAVE, tempfile.mktemp()], input='\n'.join(lines) + '\n', text=True, capture_output=True)
        v = [int(l.split()[2], 16) for l in p.stdout.splitlines() if l.startswith('K ')]
        img = open(os.path.join(roms, 'sc8850_data.bin'), 'rb').read()
        recs = [struct.unpack('>128H', img[C.XD.KIT0 + 0x50c * k:C.XD.KIT0 + 0x50c * k + 0x100])[24:88] for k in range(88)]
        kits = []
        for k in range(8):
            w = tuple(v[64 + 64 * k:64 + 64 * (k + 1)])
            m = [i for i in range(88) if recs[i] == w]
            kits.append((m[0], img[C.XD.KIT0 + 0x50c * m[0] + 0x500:C.XD.KIT0 + 0x50c * m[0] + 0x50c].decode('latin1').strip()) if m else None)
        nm = names(img)
        res[name] = ([(v[4 * i], nm(v[4 * i]), v[4 * i + 1] >> 8, v[4 * i + 2] & 0xff, bool((v[4 * i + 3] >> 8) & 0x20)) for i in range(16)], kits)
    for i in range(16):
        a, b = res['stock'][0][i], res['b105xg2'][0][i]
        mark = '' if a[0] == b[0] else '  ← 違う'
        print(f'ch{i + 1:2d}  純正 {a[1]:12s} ({a[0]:#06x}, msb {a[2]}, LSB 欄 {a[3]}, ドラム {a[4]})  改造 {b[1]:12s} ({b[0]:#06x}, msb {b[2]}, LSB 欄 {b[3]}){mark}')
    print('ドラム・セットアップ 純正', res['stock'][1])
    print('ドラム・セットアップ 改造', res['b105xg2'][1])


if __name__ == '__main__':
    main()
