#!/usr/bin/env python3
"""RTOS の管理区画 0xfffff000-0xfffff374 への書き込みを、起動から曲の途中まで数える (2026-12-19、内蔵 RAM の並べ替えの調べ)。

    local/venv/bin/python local/analysis/rtos_area/wmap.py IMAGE.bin SONG.mid 秒
番地ごとに書いた回数と、書いた命令の番地 (pc) を出す。
"""
import collections
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in ('tools', 'tools/common', 'tools/firmware'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_bench as B  # noqa: E402

img, song, sec = sys.argv[1], sys.argv[2], float(sys.argv[3])
out, t = [], 0
for l in S.script(song, tail=0.5).lines[1:]:
    out.append(l)
    if l.startswith('wait '):
        t += int(l.split()[1])
        if t > sec * 32000:
            break
env = dict(os.environ, XPTRACE_WRITEPC=os.environ.get('RANGE', 'ffff000 ffff374'))   # (見張りは番地の上位 4 ビットを落として比べる。RANGE で替えられる)
r = subprocess.run([X.DRIVER, B.emu_roms(img), X.WAVE, os.devnull], input='\n'.join(['writes 0'] + out) + '\n', text=True,
                   capture_output=True, env=env)
cnt = collections.Counter()
pcs = collections.defaultdict(collections.Counter)
for l in r.stderr.splitlines():
    f = l.split()
    if len(f) >= 6 and f[0] == 'W':
        a, w, pc = int(f[2], 16) | (0xf0000000 if int(f[2], 16) >= 0xff00000 else 0), int(f[3]), f[5]
        for k in range(w):
            cnt[a + k] += 1
        pcs[a][pc] += 1
for a in sorted(pcs):
    print(f'{a:08x} {cnt[a]:8d}  ' + ' '.join(f'{p}:{n}' for p, n in pcs[a].most_common(6)))
