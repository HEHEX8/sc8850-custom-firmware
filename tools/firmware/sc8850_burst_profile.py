#!/usr/bin/env python3
"""Where the SH spends its time in a window of a song, per task and per function (self time, with callers): the
xptrace timeline sampler ('profile 2') over [T0, T1] seconds of SONG.mid played on the USB ports, mapped onto the
function map, with the task taken from the stack pointer (Build 0022 stack layout: USB0 / ASGN / SCRX moved to DRAM
0x107f000-0x107f600 by sc8850_servram.py). Prints ms per task and ms per note-on in the window, then the 22 hottest
functions of ASGN and PRON (the note-on path). A file of xptrace lines (progpatch / pokeram ...) can be put first.

    local/venv/bin/python tools/firmware/sc8850_burst_profile.py SONG.mid T0 T1 [PERIOD_STATES] [PATCH.txt]
    env IMAGE=PROGRAM.bin: a program image (e.g. a custom build) instead of the stock one

Round 58: the 64-part demo's downbeat (49.08-49.20 s, 58 note-ons) costs USB0 0.14 + SCRX 0.10 + ASGN 0.52 + PRON 0.72 ms
per note; ASGN is mostly voice stealing (the 128-voice pool is empty from bar 17 on), PRON is spread over 20+ ROM routines.
"""
import collections
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X, smf_to_xptrace as S
import sc8850_load as LD
smf, t0, t1 = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
period = int(sys.argv[4]) if len(sys.argv) > 4 else 47
prefix = [l for l in open(sys.argv[5]).read().splitlines() if l.strip()] if len(sys.argv) > 5 else []
TASKS = [('USB0',0x107f000,0x107f200),('ASGN',0x107f200,0x107f400),('SCRX',0x107f400,0x107f600),
         ('PRON',0xfffff88c,0xfffffa40),('SERV',0xfffffa40,0xfffffbf4),('PLAY',0x1050000,0x10503fc),('DISP',0x10503fc,0x10507fc),
         ('MAIN',0x10507fc,0x1050bfc),('POLL',0x1050bfc,0x1050ffc),('EFCT',0x1050ffc,0x10513fc),('idle',0x10513fc,0x10517fc)]
def task(r15):
    for n,lo,hi in TASKS:
        if lo < r15 <= hi: return n
    return f'sp{r15>>8:x}'
song = S.script(smf, tail=0.5).lines[1:]
out, t = [], 0
on_at, off_at = int(t0*32000), int(t1*32000)
pending = [(on_at, f'profile 2 {period}'), (off_at, 'profile 0')]
notes = 0
for l in song:
    if l.startswith('wait '):
        n = int(l.split()[1])
        while pending and t < pending[0][0] <= t + n:
            mark, cmd = pending.pop(0)
            out += [f'wait {mark - t}', cmd]; n -= mark - t; t = mark
        out.append(f'wait {n}'); t += n
    else:
        out.append(l)
        if on_at <= t < off_at and l.startswith('midip') and (int(l.split()[2],16) & 0xf0) == 0x90 and int(l.split()[4],16) > 0: notes += 1
tr = tempfile.mktemp()
roms = X.ROMS
if os.environ.get('IMAGE'):
    import sc8850_bench as B
    roms = B.emu_roms(os.environ['IMAGE'])
subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(prefix + ['writes 0'] + out) + '\n', text=True, capture_output=True)
rows = [l.split() for l in open(tr) if l.startswith('QT ')]
os.remove(tr)
per_task = collections.Counter(); per_task_func = collections.defaultdict(collections.Counter); callers = collections.defaultdict(collections.Counter)
for r in rows:
    pc, pr, r15 = int(r[2],16), int(r[3],16), int(r[4],16)
    tk = task(r15); per_task[tk] += 1
    f = LD.func_of(pc); fn = f'{f:06x}' if f is not None else f'pc{pc:x}'
    per_task_func[tk][fn] += 1
    pf = LD.func_of(pr); callers[(tk, fn)][f'{pf:06x}' if pf is not None else f'pr{pr:x}'] += 1
ms = lambda n: n * period / 28224.0
print(f'window {t0}-{t1} s, {notes} note-ons, {len(rows)} samples = {ms(len(rows)):.1f} ms')
for tk, n in per_task.most_common():
    print(f'  {tk:5s} {ms(n):6.1f} ms  ({ms(n)/max(1,notes):.3f} ms/note)')
for tk in os.environ.get('SHOW', 'ASGN,PRON').split(','):   # SHOW=MAIN,EFCT ... で他のタスクも
    print(f'== {tk}: top functions (self ms, ms/note) and callers')
    for fn, n in per_task_func[tk].most_common(22):
        c = ', '.join(f'{k}:{v}' for k, v in callers[(tk, fn)].most_common(3))
        print(f'  {fn:8s} {ms(n):6.2f} ms  {ms(n)/max(1,notes):.3f}   <- {c}')
