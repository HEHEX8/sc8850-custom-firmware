#!/usr/bin/env python3
"""曲の区間を流し、指定したタスクの時間を命令の番地ごと・関数ごと (呼び出し元つき) に数える (2026-12-19、SERV 以外を詰める調べ)。

    local/venv/bin/python local/analysis/other_tasks/taskpc.py SONG.mid T0 T1 タスク [IMAGE.bin] [PATCH.txt]
タスクの見分けは tools/firmware/sc8850_burst_profile.py と同じ (スタックの番地)。xptrace の 'profile 2' の見本 (47 ステートおき)。
"""
import collections
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in ('tools', 'tools/common', 'tools/firmware'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_load as LD  # noqa: E402

smf, t0, t1, want = sys.argv[1], float(sys.argv[2]), float(sys.argv[3]), sys.argv[4]
image = sys.argv[5] if len(sys.argv) > 5 else None
prefix = [l for l in open(sys.argv[6]).read().splitlines() if l.strip()] if len(sys.argv) > 6 else []
PERIOD = 47
TASKS = [('USB0', 0x107f000, 0x107f200), ('SCRX', 0x107f400, 0x107f600),
         # (2026-12-19 直し: 内蔵 RAM のスタックは stackfit の割り振り。タスクの表 0x201008 の初めの SP と同じ。前は ASGN を PRON と、PRON の上の方を SERV と数えていた)
         ('ASGN', 0xfffff840, 0xfffff9bc), ('PRON', 0xfffff9bc, 0xfffffad4), ('SERV', 0xfffffad4, 0xfffffbf4), ('PLAY', 0x1050000, 0x10503fc), ('DISP', 0x10503fc, 0x10507fc),
         ('MAIN', 0x10507fc, 0x1050bfc), ('POLL', 0x1050bfc, 0x1050ffc), ('EFCT', 0x1050ffc, 0x10513fc), ('idle', 0x10513fc, 0x10517fc)]


def task(r15):
    for n, lo, hi in TASKS:
        if lo < r15 <= hi:
            return n
    return f'sp{r15 >> 8:x}'


out, t = [], 0
pend = [(int(t0 * 32000), f'profile 2 {PERIOD}'), (int(t1 * 32000), 'profile 0')]
for l in S.script(smf, tail=0.5).lines[1:]:
    if l.startswith('wait '):
        n = int(l.split()[1])
        while pend and t < pend[0][0] <= t + n:
            m, c = pend.pop(0)
            out += [f'wait {m - t}', c]
            n -= m - t
            t = m
        out.append(f'wait {n}')
        t += n
    else:
        out.append(l)
    if not pend:
        break
roms = X.ROMS
if image:
    import sc8850_bench as B
    roms = B.emu_roms(image)
tr = tempfile.mktemp()
subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(prefix + ['writes 0'] + out) + '\n', text=True, capture_output=True)
rows = [l.split() for l in open(tr) if l.startswith('QT ')]
os.remove(tr)
ms = lambda n: n * PERIOD / 28224.0
pcs, fn, cal, tk = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
for r in rows:
    pc, pr, r15 = int(r[2], 16), int(r[3], 16), int(r[4], 16)
    k = task(r15)
    tk[k] += 1
    if k != want:
        continue
    pcs[pc] += 1
    f = LD.func_of(pc)
    fk = f'{f:06x}' if f is not None else f'pc{pc:x}'
    fn[fk] += 1
    g = LD.func_of(pr)
    cal[(fk, f'{g:06x}' if g is not None else f'pr{pr:x}')] += 1
print(f'{t0}-{t1} 秒、全体 {ms(len(rows)):.1f} ms: ' + '、'.join(f'{k} {ms(v):.1f}' for k, v in tk.most_common()))
print(f'== {want} の関数 (自分の分 ms)')
for f, n in fn.most_common(25):
    cs = ', '.join(f'{c}:{ms(m):.1f}' for (ff, c), m in cal.most_common() if ff == f)[:120]
    print(f'  {f:10s} {ms(n):7.2f}  <- {cs}')
rng = os.environ.get('RANGE')   # RANGE=lo-hi (16 進): その範囲の命令はすべて番地の順に出す
print(f'== {want} の命令の番地 (' + (f'範囲 {rng}' if rng else '上位 60') + ')')
sel = sorted((pc, n) for pc, n in pcs.items() if int(rng.split('-')[0], 16) <= pc < int(rng.split('-')[1], 16)) if rng else pcs.most_common(60)
for pc, n in sel:
    print(f'  {pc:08x} {ms(n):7.2f}')
