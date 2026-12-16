#!/usr/bin/env python3
"""Exhaustive XG parameter sweep (local/definitions/xg_address_map.txt, the MU2000 map, a superset of what the
SC-8850 takes): XG System On, then every value to every parameter (part 1 / drum setup 1 note 36;
1-byte parameters 0-127, wider ones edge patterns). After each write the firmware is asked
(xptrace 'rangescan') for out-of-range parameters; CPU exceptions (XPTRACE_EXC) and requests for
the DEBUG MAIN screen are counted per job. Hits go to OUT/hits_xg.tsv.

    local/venv/bin/python tools/bughunt/sc8850_xg_sweep.py OUT [--jobs 9]
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_fuzz import MODES  # noqa: E402

ROOT = os.path.dirname(os.path.abspath(__file__))
WIDE = [0x00, 0x01, 0x08, 0x0f, 0x10, 0x3f, 0x40, 0x7f]
RESETS = {'XGSYSTEMON', 'ALLPARAMETERRESET', 'DRUMSETUPRESET'}
SCANS = ['rangescan 0 179 0 0', 'rangescan 180 330 0 0', 'rangescan 180 330 9 9', 'rangescan 331 400 0 0', 'rangescan 900 930 0 0']


def entries():
    out = []
    for l in open(os.path.join(ROOT, '..', '..', 'local', 'definitions', 'xg_address_map.txt')):
        f = l.rstrip('\n').split('|')
        if len(f) < 5 or f[4] in RESETS:
            continue
        a = f[1].replace('qq', '00').replace('s', '0').replace('nn', '24')
        out.append((f[0], a, int(f[2]), f[4]))
    return out


def values(size):
    if size == 1:
        return [[v] for v in range(128)]
    return [([a, b] + [b] * (size - 2))[:size] for a in WIDE for b in WIDE]


def job(chunk):
    lines = ['wait 3200']
    for model, a, size, name in chunk:
        lines += ['midi ' + MODES['xg'], 'wait 3200']
        for v in values(size):
            lines += [f'midi f0 43 10 {model} {a[0:2]} {a[2:4]} {a[4:6]} ' + ' '.join('%02x' % b for b in v) + ' f7', 'wait 64',
                      f"echo {model} {a} {name} {' '.join('%02x' % b for b in v)}"] + SCANS
    tr = tempfile.mktemp()
    env = dict(os.environ, XPTRACE_EXC='1', XPTRACE_WRITEPC='105fe6e 105fe70')
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True, env=env)
    if os.path.exists(tr):
        os.remove(tr)
    out, tag = [], None
    for l in r.stdout.splitlines():
        if l.startswith('E '):
            tag = l[2:]
        elif l.startswith('R ') and int(l.split()[1]) != 232:
            out.append(f'{tag}\t{l}')
    exc = [l for l in r.stderr.splitlines() if l.startswith('X ')]
    s0 = [l for l in r.stderr.splitlines() if l.startswith('W ') and l.split()[4] == '0']
    return chunk[0][3], out, exc, s0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--chunk', type=int, default=12)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    e = entries()
    chunks = [e[i:i + a.chunk] for i in range(0, len(e), a.chunk)]
    with ThreadPoolExecutor(a.jobs) as ex, open(os.path.join(a.out, 'hits_xg.tsv'), 'w') as f:
        for name, out, exc, s0 in ex.map(job, chunks):
            f.write(''.join(o + '\n' for o in out) + ''.join(f'EXC {name}\t{x}\n' for x in exc) + ''.join(f'SCREEN0 {name}\t{x}\n' for x in s0))
            f.flush()
            print(name, len(out), len(exc), len(s0), flush=True)


if __name__ == '__main__':
    main()
