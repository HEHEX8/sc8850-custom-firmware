#!/usr/bin/env python3
"""#27 / #43 の修正 (bugfix4) の作業 RAM 0x1007400〜0x1007480 をエミュで見る (2026-12-16)。
    SC8850_ROMS=... local/venv/bin/python local/analysis/bugcheck/b43_ram.py"""
import os, sys, subprocess, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'common')); sys.path.insert(0, os.path.join(ROOT, 'tools'))
import xp_probe as X
def ram(msgs):
    tmp = tempfile.mkdtemp(); r = os.path.join(tmp, 'r.bin')
    lines = ['writes 0', 'wait 3200'] + sum([[f'midi {m}', 'wait 3200'] for m in msgs], []) + [f'dumpram {r}']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), os.path.join(tmp, 'a.raw')], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    return open(r, 'rb').read()
P = open(os.path.join(X.ROMS, 'sc8850_program.bin'), 'rb').read()
print('像の 0x2d4800:', P[0xd4800:0xd4808].hex(' '), ' 0x207f88:', P[0x7f88:0x7f94].hex(' '))
for name, msgs in (('XG On', ['f0 43 10 4c 00 00 7e 00 f7']),
                   ('XG On → 30 26 00 → ch2 DRUM', ['f0 43 10 4c 00 00 7e 00 f7', 'f0 43 10 4c 30 26 00 4c f7', 'f0 43 10 4c 08 01 07 01 f7'])):
    m = ram(msgs); a = m[0x7400:0x7480]
    print(f'== {name}: 旗 {a[0]} / {a[1]}')
    print('  セットアップの控え', [hex(int.from_bytes(a[0x10 + 4 * i:0x14 + 4 * i], 'big')) for i in range(8)])
    print('  パートの控え', a[0x40:0x80].hex(' '))
