#!/usr/bin/env python3
"""ボイスの構造体 (0x1022024 から 0x1e4 B おき、128 個) の各オフセットを、どの PC が読み書きしたかを曲で数える (2026-12-18)。
    SC8850_ROMS=<組> voiceread.py SONG.mid 秒 > 出力
写し戻しの区間をまとめてよいか (ROM が触らないロングに古い値を書いても、ほかに読む所が無いか) を見るため。"""
import collections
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
import smf_to_xptrace as S  # noqa: E402

V0, ST, N = 0x1022024, 0x1e4, 128
smf, sec = sys.argv[1], float(sys.argv[2])
out, t, lim = [], 0, int(sec * 32000)
for l in S.script(smf, tail=0).lines[1:]:
    if l.startswith('wait '):
        n = min(int(l.split()[1]), lim - t)
        if n <= 0:
            break
        out.append(f'wait {n}')
        t += n
    else:
        out.append(l)
tr = tempfile.mktemp()
r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(out + ['readpc 0 0']) + '\n', text=True, capture_output=True,
                   env=dict(os.environ, XPTRACE_READPC=f'{V0:x} {V0 + ST * N:x}'))
lines = open(tr).read().splitlines()
os.remove(tr)
rd = collections.defaultdict(collections.Counter)
for l in lines:
    if l.startswith('P '):
        _, a, pc, n = l.split()
        a, pc = int(a, 16), int(pc, 16)
        rd[(a - V0) % ST][pc] += int(n)
for off in sorted(rd):
    print(f'+{off:03x}', ' '.join(f'{pc:x}:{n}' for pc, n in rd[off].most_common(8)))
