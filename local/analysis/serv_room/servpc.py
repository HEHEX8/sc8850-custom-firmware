#!/usr/bin/env python3
"""SERV の時間を命令単位で数える (時間割のサンプラー 'profile 2' を曲の区間にかけ、SERV のスタックの標本だけを PC ごとに集計)。
関数ごとの合計と、指定した番地の範囲の命令ごとの時間を出す。

    SC8850_ROMS=<組> local/venv/bin/python local/analysis/serv_room/servpc.py SONG.mid T0 T1 [PATCH.txt] > out.txt
"""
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
import sc8850_load as LD  # noqa: E402

PERIOD = 47
SERV_SP = (0xfffffa40, 0xfffffbf4)
smf, t0, t1 = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
prefix = [l for l in open(sys.argv[4]).read().splitlines() if l.strip()] if len(sys.argv) > 4 else []
song = S.script(smf, tail=0.5).lines[1:]
out, t = [], 0
pending = [(int(t0 * 32000), f'profile 2 {PERIOD}'), (int(t1 * 32000), 'profile 0')]
for l in song:
    if l.startswith('wait '):
        n = int(l.split()[1])
        while pending and t < pending[0][0] <= t + n:
            mark, cmd = pending.pop(0)
            out += [f'wait {mark - t}', cmd]
            n -= mark - t
            t = mark
        out.append(f'wait {n}')
        t += n
    else:
        out.append(l)
tr = tempfile.mktemp()
subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(prefix + ['writes 0'] + out) + '\n', text=True, capture_output=True)
pcs = collections.Counter()
tot = 0
for l in open(tr):
    if not l.startswith('QT '):
        continue
    r = l.split()
    tot += 1
    pc, r15 = int(r[2], 16), int(r[4], 16)
    if SERV_SP[0] < r15 <= SERV_SP[1]:
        pcs[pc] += 1
os.remove(tr)
ms = lambda n: n * PERIOD / 28224.0
serv = sum(pcs.values())
print(f'区間 {t0}-{t1} s: 全体 {ms(tot):.0f} ms、SERV {ms(serv):.0f} ms ({serv / tot * 100:.1f} %)')
fn = collections.Counter()
for pc, n in pcs.items():
    f = LD.func_of(pc)
    fn[f'{f:06x}' if f is not None else f'pc{pc & ~0xff:x}'] += n
print('== 関数ごと (SERV の中の %)')
for f, n in fn.most_common(40):
    print(f'  {f:10s} {ms(n):8.1f} ms  {n / serv * 100:5.1f} %')
print('== 命令ごと (上位 80)')
for pc, n in pcs.most_common(80):
    print(f'  {pc:08x} {ms(n):8.1f} ms  {n / serv * 100:5.2f} %')
