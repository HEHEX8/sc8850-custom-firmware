#!/usr/bin/env python3
"""#45: XG のドラムの拡張 (3n rr 01 Pitch Fine など、sc8850_xgextra.py) を引く側の番号の出し方を確かめる (2026-12-16)。
書く側は 3n の n = セットアップ 0〜7 をそのまま表の番号にし、引く側は (パートの +0x0e >> 1) & 7 にしている疑い。
XG On のあと、ドラムのパートの鍵 38 を鳴らし、3n rr 01 (Pitch Fine、鍵 38) = 0x7f を 1 つ送ってから、もう一度鳴らす。前後の差で、効いたパートが分かる。
パート: A10 (セットアップ 0)、B10 (2)、C10 (4)、A01 に CC0 = 127 (A の Drum2 = 1)。n = 0〜5 を送り分ける。
    SC8850_ROMS=... local/venv/bin/python local/analysis/bugcheck/b45_setup.py"""
import os, sys, subprocess, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'common')); sys.path.insert(0, os.path.join(ROOT, 'tools'))
import xp_probe as X
XGON = 'f0 43 10 4c 00 00 7e 00 f7'
PARTS = [('A10 (0)', 0, 9, []), ('A01 Drum2 (1)', 0, 0, ['b0 00 7f', 'b0 20 00', 'c0 00']), ('B10 (2)', 1, 9, []), ('C10 (4)', 2, 9, [])]
def diff(part, n):
    name, port, ch, setup = part
    tmp = tempfile.mkdtemp(); raw = os.path.join(tmp, 'a.raw')
    hit = [f'midip {port} {0x90 | ch:02x} 26 64', 'wait 12000', f'midip {port} {0x80 | ch:02x} 26 00', 'wait 12000']
    lines = ['writes 0', 'wait 3200', f'midi {XGON}', 'wait 6400'] + [f'midip {port} ' + m.replace('b0', f'{0xb0 | ch:02x}').replace('c0', f'{0xc0 | ch:02x}') for m in setup] + \
            [f'midip {port} {0xb0 | ch:02x} 5b 00', f'midip {port} {0xb0 | ch:02x} 5d 00', 'wait 3200'] + hit + [f'midi f0 43 10 4c 3{n} 26 01 7f f7', 'wait 3200'] + hit
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), raw], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    a = np.fromfile(raw, np.float32).reshape(-1, 2)
    nz = np.nonzero(np.abs(a).max(1) > 1e-6)[0]; cut = np.nonzero(np.diff(nz) > 3200)[0]; st = [nz[0]] + list(nz[cut + 1])
    x, y = a[st[0]:st[0] + 6000], a[st[1]:st[1] + 6000]
    return 20 * np.log10(np.sqrt(((x - y) ** 2).mean()) / np.sqrt((x ** 2).mean()) + 1e-12)
print('前後の差 (dB、−240 = 効かない)   ' + '  '.join(f'3{n} rr 01' for n in range(6)))
for p in PARTS:
    print(f'{p[0]:16s} ' + '  '.join(f'{diff(p, n):8.1f}' for n in range(6)))
