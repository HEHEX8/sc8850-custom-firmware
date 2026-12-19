#!/usr/bin/env python3
"""Build 0157: 映像入りの SMF をエミュで流し、終わりに DRAM を書き出して、輪の状態 (捨てた通の数など) を見る。

    SC8850_ROMS=... local/venv/bin/python local/analysis/bitmap_compress/ringcheck.py SONG_LCD.mid
"""
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in ('tools', 'tools/common', 'tools/custom'):
    sys.path.insert(0, str(HERE.parents[2] / p))
import toolpath  # noqa: E402,F401
import smf_to_xptrace as S  # noqa: E402
import xp_probe as X  # noqa: E402
import sc8850_bitmapfx as FX  # noqa: E402

with tempfile.TemporaryDirectory() as td:
    ram = Path(td) / 'ram.bin'
    lines = S.script(sys.argv[1], tail=0.5).lines + [f'dumpram {ram}']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, str(Path(td) / 'trace')], input='\n'.join(lines) + '\n', text=True,
                   capture_output=True, check=True)
    d = ram.read_bytes()
base = 0x1000000
rd = lambda a: int.from_bytes(d[a - base:a - base + 4], 'big')
print(f'DRAM {len(d)} B: 書く位置 {rd(FX.VWR)} / 読む位置 {rd(FX.VRD)} / 捨てた通 {rd(FX.VDROP)} / LO {rd(FX.VLO)} HI {rd(FX.VHI)} / 同期 {rd(FX.VSYNC)}')
