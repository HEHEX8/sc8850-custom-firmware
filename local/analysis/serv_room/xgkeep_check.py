#!/usr/bin/env python3
"""xgkeep の働きをエミュで確かめる (2026-12-18、Build 0162 の向け替えの確かめ)。  xgkeep_check.py <roms の組>...
XG System On → 外から Roland DT1 (パート 1 の Reverb Send、リセットではない) → つまみ (パネルの値の変更) → GS リセット の各時点で
XG の旗 0x1052ca0 と、パート 1 の Reverb Send を読む。"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in ('tools', 'tools/common', 'tools/firmware'):
    sys.path.insert(0, str(HERE.parents[2] / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402


def roland(addr, data):
    body = bytes(addr) + bytes(data)
    return bytes([0xf0, 0x41, 0x10, 0x42, 0x12]) + body + bytes([(128 - sum(body) % 128) % 128, 0xf7])


steps = [('XG On', bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7')),
         ('外から DT1', roland([0x40, 0x11, 0x13], [0x55])),
         ('つまみ +3', None),
         ('GS リセット', roland([0x40, 0x00, 0x7f], [0x00]))]
for roms in sys.argv[1:]:
    d = tempfile.mkdtemp()
    lines = ['wait 320000']
    for k, (name, m) in enumerate(steps):
        lines += [f'midip 0 {m.hex(" ")}'] if m else ['encoder 1', 'wait 3200', 'encoder 1', 'wait 3200', 'encoder 1']
        lines += ['wait 32000', f'dumpram {d}/r{k}.bin']
    tr = os.path.join(d, 't')
    subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    out = []
    for k, (name, _) in enumerate(steps):
        r = open(f'{d}/r{k}.bin', 'rb').read()
        out.append(f'{name}: XG の旗 {int.from_bytes(r[0x52ca0:0x52ca2], "big")}')
    print(Path(roms).name, ' / '.join(out))
    # 2 つの組の RAM の違い (時点ごと) は呼び出し側で比べる
    os.makedirs(HERE / 'work' / 'xgkeep', exist_ok=True)
    for k in range(len(steps)):
        os.replace(f'{d}/r{k}.bin', HERE / 'work' / 'xgkeep' / f'{Path(roms).name}_{k}.bin')
