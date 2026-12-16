#!/usr/bin/env python3
"""Where the SC-8850's SH spends its time: statistical PC sampling in the emulator (xptrace 'profile',
a scheduler event every 97 states of the 28.224 MHz SH), mapped onto the function map.

    local/venv/bin/python tools/firmware/sc8850_load.py idle [seconds]
    local/venv/bin/python tools/firmware/sc8850_load.py smf SONG.mid [--from S] [--to S]
    local/venv/bin/python tools/firmware/sc8850_load.py script FILE      (an xptrace script; profile 1 / 0 added around it)

Reports the busy fraction (time outside the idle task; the firmware never SLEEPs: its idle task 0x2208ac
checks the stack guards and counts RAM 0x1052cd4), the busiest 1 ms blocks, the functions with the most
samples (self time, by interrupt mask level: 0 = main loop, >0 = interrupt handlers) and their callers.
"""
import argparse
import bisect
import collections
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
PERIOD = 97
# RTOS tasks (table 0x201008, 20 B: entry, initial SP, TCB, queue, arg). Names from the stack guard table
# 0x220bd0 (checked by the idle task 0x220ba2): the guard word at each task's initial SP carries its name.
TASKS = [  # (name, entry, stack low (exclusive), initial SP)
    ('USB0', 0x2761fc, 0xfffff374, 0xfffff524), ('ASGN', 0x21f818, 0xfffff524, 0xfffff6d8),
    ('SCRX', 0x25a608, 0xfffff6d8, 0xfffff88c), ('PRON', 0x21fa20, 0xfffff88c, 0xfffffa40),
    ('SERV', 0x21fa9c, 0xfffffa40, 0xfffffbf4), ('PLAY', 0x2767a2, 0x1050000, 0x10503fc),
    ('DISP', 0x272b22, 0x10503fc, 0x10507fc), ('MAIN', 0x220e04, 0x10507fc, 0x1050bfc),
    ('POLL', 0x2749f4, 0x1050bfc, 0x1050ffc), ('EFCT', 0x26fd6c, 0x1050ffc, 0x10513fc),
    ('idle', 0x2208ac, 0x10513fc, 0x10517fc)]


PREFIX = []  # script lines before everything (e.g. progpatch lines from tools/custom/sc8850_fastcopy.py)


def task_of(r15, lvl=0):
    """The task whose stack r15 is in (interrupt handlers run on the interrupted task's stack)."""
    for n, _, lo, hi in TASKS:
        if lo < r15 <= hi:
            return n
    return f'sp{r15 & ~0xff:x}'


def funcs():
    d = json.load(open(os.path.join(ROOT, 'local', 'analysis', 'funcmap.json')))
    fs = sorted((int(f['addr'], 16), int(f['end'], 16), f) for f in d['functions'])
    return fs, [a for a, _, _ in fs]


FS, STARTS = funcs()


def func_of(pc):
    i = bisect.bisect_right(STARTS, pc) - 1
    if i >= 0 and pc <= FS[i][1] + 2:
        return FS[i][0]
    return None


def name(a):
    if a is None:
        return '?'
    return f'{a:06x}'


def run(lines, period=PERIOD, env=None):
    tmp = tempfile.mkdtemp()
    tr = os.path.join(tmp, 't')
    body = PREFIX + ['writes 0'] + [f'profile 1 {period} {TASKS[-1][2]:x} {TASKS[-1][3]:x}'] + list(lines) + ['profile 0']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(body) + '\n', text=True, check=True,
                   capture_output=True, env=dict(os.environ, **(env or {})))
    hist, perms, tot = [], [], (0, 0)
    for line in open(tr):
        p = line.split()
        if not p:
            continue
        if p[0] == 'Q':
            hist.append((int(p[1], 16), int(p[2], 16), int(p[3]), int(p[4]), int(p[5], 16)))
        elif p[0] == 'QM':
            perms.append((int(p[1]), int(p[2]), int(p[3])))
        elif p[0] == 'QS':
            tot = (int(p[1]), int(p[2]))
    return hist, perms, tot


def report(hist, perms, tot, top=30):
    awake, asleep = tot
    n = awake + asleep
    tasks = collections.Counter()
    masked = collections.Counter()
    for pc, pr, lvl, c, sp in hist:
        tasks[task_of(sp)] += c
        if lvl:
            masked[task_of(sp)] += c
    print('by stack (task), with the share run at interrupt mask > 0:')
    print('  ' + ', '.join(f'{t} {100 * c / max(n, 1):.1f} % ({100 * masked[t] / c:.0f})' for t, c in tasks.most_common()))
    busy = sum(b for _, b, _ in perms)
    print(f'busy (not idle task) {100 * busy / max(n, 1):.1f} %  ({n} samples, {n * PERIOD / 28.224e6:.2f} s)')
    loads = sorted(((a / t if t else 0), ms) for ms, a, t in perms)
    if loads:
        q = [loads[int(len(loads) * f)][0] for f in (0.5, 0.9, 0.99)] + [loads[-1][0]]
        print('busy per 1 ms block: median %.0f %%, 90%% %.0f %%, 99%% %.0f %%, max %.0f %%' % tuple(100 * x for x in q))
        full = sum(1 for x, _ in loads if x >= 0.999)
        run_, best, at = 0, 0, 0
        for ms, b, t in perms:
            run_ = run_ + 1 if t and b >= t * 0.99 else 0
            if run_ > best:
                best, at = run_, ms
        print(f'blocks fully busy: {full} of {len(loads)}; longest stretch {best} ms (ending at {at / 1000:.1f} s)')
    self_ = collections.Counter()
    bylevel = collections.defaultdict(collections.Counter)
    callers = collections.defaultdict(collections.Counter)
    for pc, pr, lvl, c, sp in hist:
        f = func_of(pc)
        self_[f] += c
        bylevel[f][lvl] += c
        callers[f][func_of(pr)] += c
    lv = collections.Counter()
    for pc, pr, l, c, sp in hist:
        lv[l] += c
    print('by interrupt mask: ' + ', '.join(f'I{l} {100 * c / max(awake, 1):.1f} %' for l, c in sorted(lv.items())))
    print(f'{"func":>8} {"% busy":>7} {"% all":>6}  levels / callers')
    for f, c in self_.most_common(top):
        levels = ' '.join(f'I{l}:{v}' for l, v in sorted(bylevel[f].items()))
        cs = ', '.join(f'{name(k)} {100 * v / c:.0f}%' for k, v in callers[f].most_common(3))
        print(f'{name(f):>8} {100 * c / awake:7.2f} {100 * c / n:6.2f}  {levels} | {cs}')
    return self_


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['idle', 'smf', 'script'])
    ap.add_argument('arg', nargs='?')
    ap.add_argument('--from', dest='t0', type=float, default=0)
    ap.add_argument('--to', dest='t1', type=float, default=None)
    ap.add_argument('--top', type=int, default=30)
    ap.add_argument('--din', action='store_true', help='MIDI through the DIN input (31250 baud) instead of USB')
    ap.add_argument('--patch', help='file of xptrace script lines put first (progpatch ...)')
    a = ap.parse_args()
    if a.patch:
        PREFIX[:] = open(a.patch).read().splitlines()
    env = {'XPTRACE_DIN': '1'} if a.din else {}
    if a.mode == 'idle':
        lines = [f'wait {int(float(a.arg or 2) * 32000)}']
    elif a.mode == 'smf':
        import smf_to_xptrace as S
        lines = S.script(a.arg, tail=0.5).lines[1:]
    else:
        lines = open(a.arg).read().splitlines()
    report(*run(lines, env=env), top=a.top)
