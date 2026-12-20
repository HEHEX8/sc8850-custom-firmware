#!/usr/bin/env python3
"""SC-8850 の SH がどこで時間を使うか。エミュで PC を統計的に拾い (xptrace の 'profile'、28.224 MHz の SH の
97 ステートごとにスケジューラーの事象)、関数の地図に当てはめる。

    local/venv/bin/python tools/firmware/sc8850_load.py idle [seconds]
    local/venv/bin/python tools/firmware/sc8850_load.py smf SONG.mid [--from S] [--to S]
    local/venv/bin/python tools/firmware/sc8850_load.py script FILE      (xptrace の台本。前後に profile 1 / 0 を足す)

忙しさの割合 (アイドルのタスクの外の時間。ファームは SLEEP しない: アイドルのタスク 0x2208ac はスタックの番兵を確かめ、
RAM 0x1052cd4 を数える)、いちばん忙しい 1 ms の区間、拾った数の多い関数 (自分の時間、割り込みのマスクの段ごと:
0 = 主ループ、>0 = 割り込みの処理) とその呼び手を出す。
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
# RTOS のタスク (表 0x201008、20 B: 入口、最初の SP、TCB、待ち行列、引数)。名前はスタックの番兵の表 0x220bd0 から
# (アイドルのタスク 0x220ba2 が確かめる): 各タスクの最初の SP にある番兵の語が名前を持つ。
TASKS = [  # (名前, 入口, スタックの下端 (含まない), 最初の SP)
    ('USB0', 0x2761fc, 0xfffff374, 0xfffff524), ('ASGN', 0x21f818, 0xfffff524, 0xfffff6d8),
    ('SCRX', 0x25a608, 0xfffff6d8, 0xfffff88c), ('PRON', 0x21fa20, 0xfffff88c, 0xfffffa40),
    ('SERV', 0x21fa9c, 0xfffffa40, 0xfffffbf4), ('PLAY', 0x2767a2, 0x1050000, 0x10503fc),
    ('DISP', 0x272b22, 0x10503fc, 0x10507fc), ('MAIN', 0x220e04, 0x10507fc, 0x1050bfc),
    ('POLL', 0x2749f4, 0x1050bfc, 0x1050ffc), ('EFCT', 0x26fd6c, 0x1050ffc, 0x10513fc),
    ('idle', 0x2208ac, 0x10513fc, 0x10517fc)]


PREFIX = []  # 何よりも前に置く台本の行 (例: tools/custom/sc8850_fastcopy.py の progpatch の行)


def task_of(r15, lvl=0):
    """r15 がスタックの中にあるタスク (割り込みの処理は、割り込まれたタスクのスタックで走る)。"""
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
    print('スタック (タスク) ごと、括弧は割り込みのマスク > 0 で走った割合:')
    print('  ' + ', '.join(f'{t} {100 * c / max(n, 1):.1f} % ({100 * masked[t] / c:.0f})' for t, c in tasks.most_common()))
    busy = sum(b for _, b, _ in perms)
    print(f'忙しさ (アイドルのタスク以外) {100 * busy / max(n, 1):.1f} %  ({n} サンプル、{n * PERIOD / 28.224e6:.2f} 秒)')
    loads = sorted(((a / t if t else 0), ms) for ms, a, t in perms)
    if loads:
        q = [loads[int(len(loads) * f)][0] for f in (0.5, 0.9, 0.99)] + [loads[-1][0]]
        print('1 ms の区間ごとの忙しさ: 中央値 %.0f %%、90%% %.0f %%、99%% %.0f %%、最大 %.0f %%' % tuple(100 * x for x in q))
        full = sum(1 for x, _ in loads if x >= 0.999)
        run_, best, at = 0, 0, 0
        for ms, b, t in perms:
            run_ = run_ + 1 if t and b >= t * 0.99 else 0
            if run_ > best:
                best, at = run_, ms
        print(f'まるごと忙しい区間: {len(loads)} のうち {full}。最長の連続 {best} ms ({at / 1000:.1f} 秒で終わる)')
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
    print('割り込みのマスクごと: ' + ', '.join(f'I{l} {100 * c / max(awake, 1):.1f} %' for l, c in sorted(lv.items())))
    print(f'{"関数":>8} {"% 忙":>7} {"% 全":>6}  段 / 呼び手')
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
    ap.add_argument('--din', action='store_true', help='MIDI を USB でなく DIN の入力 (31250 baud) から入れる')
    ap.add_argument('--patch', help='先頭に置く xptrace の台本の行のファイル (progpatch ...)')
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
