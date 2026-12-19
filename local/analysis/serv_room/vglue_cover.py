#!/usr/bin/env python3
"""Build 0164 の取り込み版ボイスのつなぎで、どの道を通ったかを曲全体で数える (2026-12-19)。

    SC8850_ROMS=<組> local/venv/bin/python local/analysis/serv_room/vglue_cover.py SONG.mid [秒]
xptrace の readpc で servtight の範囲 (0x2d1400-0x2d2000、0165 から枠の関数 0x2d1c00 も) の定数の読みを、読んだ PC ごとに数える。
定数を読む命令は道ごとに 1 つあるので、その PC の回数 = その道を通った回数。
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in ('tools', 'tools/common', 'tools/firmware', 'tools/custom'):
    sys.path.insert(0, str(HERE.parents[2] / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sh2dis as SD  # noqa: E402

smf = sys.argv[1]
lim = int(float(sys.argv[2]) * 32000) if len(sys.argv) > 2 else None
out, t = [], 0
for l in S.script(smf, tail=1.0).lines[1:]:
    if l.startswith('wait ') and lim is not None:
        n = min(int(l.split()[1]), lim - t)
        if n <= 0:
            break
        out.append(f'wait {n}')
        t += n
    else:
        out.append(l)
tr = tempfile.mktemp()
r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(['writes 0', 'readpc 2d1400 2d2000'] + out + ['readpc 0 0']) + '\n',
                   text=True, capture_output=True)
lines = open(tr).read().splitlines() + r.stdout.splitlines()
os.remove(tr)
img = open(Path(X.ROMS) / 'sc8850_program.bin', 'rb').read()
cnt = {}
for l in lines:
    if l.startswith('P '):
        _, a, pc, n = l.split()
        pc = int(pc, 16)
        cnt[pc] = cnt.get(pc, 0) + int(n)
print(f'定数を読んだ命令 {len(cnt)} か所')
for pc in sorted(cnt):
    print(f'  {pc:06x} {cnt[pc]:8d}  {SD.decode(img, pc, 0x200000)[0] if 0x200000 <= pc < 0x400000 else ""}')
err = [l for l in r.stdout.splitlines() + r.stderr.splitlines() if 'xception' in l or '例外' in l]
print('例外の行:', len(err), err[:5])
