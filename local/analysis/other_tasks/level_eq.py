#!/usr/bin/env python3
"""パートのメーターのレベル: 元の 0x204e90 と levelfast の新しい関数を、曲の同じ時点で 64 パートぶん呼んで比べる (2026-12-19、Build 0168)。

    local/venv/bin/python local/analysis/other_tasks/level_eq.py SONG.mid 秒,秒,... NEW.bin
NEW.bin の 0x204e90 の跳び口を元に戻した像 (新しい関数は置いたまま) で流し、calltime で両方を呼ぶ (呼んだ後は状態を戻す)。
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in ('tools', 'tools/common', 'tools/firmware', 'tools/custom'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_bench as B  # noqa: E402
import sc8850_levelfast as LF  # noqa: E402

smf, times, new = sys.argv[1], [float(x) for x in sys.argv[2].split(',')], sys.argv[3]
img = bytearray(open(new, 'rb').read())
img[LF.ENTRY - LF.BASE:LF.ENTRY - LF.BASE + len(LF.ENTRY_ORIG)] = LF.ENTRY_ORIG
tmp = tempfile.mktemp(suffix='.bin')
open(tmp, 'wb').write(img)

calls = []
for port in range(4):
    for part in range(16):
        if os.environ.get('TRACE1') and (part, port) == (0, 1):   # TRACE1=1: パート 1 / ポート 1 の 1 回だけを 1 命令ずつ出す
            calls += [f'calltime {LF.ORG:x} {part} {port} -1']
            continue
        if os.environ.get('TRACE1'):
            continue
        if os.environ.get('STEPS'):   # STEPS=1: 新しい関数だけを 1 命令ずつ (命令ごとのステートを出す)
            calls += [f'calltime {LF.ORG:x} {part} {port} -1']
        else:
            calls += [f'calltime {LF.ENTRY:x} {part} {port}', f'calltime {LF.ORG:x} {part} {port}']
pend = [(int(t * 32000), calls) for t in times]
out, t = [], 0
for l in S.script(smf, tail=0.5).lines[1:]:
    if l.startswith('wait '):
        n = int(l.split()[1])
        while pend and t < pend[0][0] <= t + n:
            m, c = pend.pop(0)
            out += [f'wait {m - t}'] + c
            n -= m - t
            t = m
        out.append(f'wait {n}')
        t += n
    else:
        out.append(l)
    if not pend:
        break
p = subprocess.run([X.DRIVER, B.emu_roms(tmp), X.WAVE, os.devnull], input='\n'.join(['writes 0'] + out) + '\n', text=True, capture_output=True)
os.remove(tmp)
if os.environ.get('TRACE1'):
    ts = [l.split()[1] for l in p.stdout.splitlines() if l.startswith('TS ')]
    print(len(ts), ' '.join(ts[:150]))
    sys.exit()
if os.environ.get('STEPS'):
    import collections
    st, n = collections.Counter(), collections.Counter()
    for l in p.stdout.splitlines():
        if l.startswith('TS '):
            _, pc, s_ = l.split()
            st[pc] += int(s_)
            n[pc] += 1
    tot = sum(st.values())
    print(f'計 {tot} ステート')
    for pc, v in sorted(st.items(), key=lambda x: int(x[0], 16)):
        print(f'  {pc} {v:7d} {n[pc]:6d}  {v / n[pc]:5.1f}')
    sys.exit()
rows = [l.split() for l in p.stdout.splitlines() if l.startswith('T ')]
bad = nz = 0
so = sn = 0
for k in range(0, len(rows), 2):
    a, b = rows[k], rows[k + 1]
    so += int(a[4])
    sn += int(b[4])
    nz += a[5] != '0'
    if a[5] != b[5]:
        bad += 1
        if bad <= 5:
            print('違い', a, b)
print(f'{len(rows) // 2} 回、返す値の違い {bad}、0 でない値 {nz}、ステート 元 {so} → 新 {sn} ({(sn - so) / max(so, 1) * 100:+.1f} %)')
