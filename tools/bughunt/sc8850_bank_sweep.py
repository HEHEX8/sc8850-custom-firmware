#!/usr/bin/env python3
"""Exhaustive bank/program select sweep: for each system mode, MSB, LSB and program number,
selects the tone on part 1 and part 10 and asks the firmware (xptrace 'rangescan') whether any
part parameter (IDs 180-330) of those parts or a panel pseudo parameter (900-930) is outside its own range. Out-of-range selections go to OUT/hits.tsv.

    local/venv/bin/python tools/bughunt/sc8850_bank_sweep.py OUT [--jobs 10]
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

MODES = {'gs': 'f0 41 10 42 12 40 00 7f 00 41 f7', 'gm1': 'f0 7e 7f 09 01 f7', 'gm2': 'f0 7e 7f 09 03 f7',
         'xg': 'f0 43 10 4c 00 00 7e 00 f7'}
LSBS = [0, 1, 2, 3, 4, 5, 6, 8, 16, 32, 64, 116, 117, 118, 119, 120, 126, 127]


def job(mode, msbs):
    lines = ['wait 3200', 'midi ' + MODES[mode], 'wait 16000']
    for msb in msbs:
        for lsb in LSBS:
            for pc in range(128):
                lines += [f'midi b0 00 {msb:02x} 20 {lsb:02x}', f'midi c0 {pc:02x}',
                          f'midi b9 00 {msb:02x} 20 {lsb:02x}', f'midi c9 {pc:02x}', 'wait 640',
                          f'echo {mode} {msb} {lsb} {pc}', 'rangescan 180 330 0 0', 'rangescan 180 330 9 9', 'rangescan 900 930 0 0']
    tr = tempfile.mktemp()
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    if os.path.exists(tr):
        os.remove(tr)
    out, tag = [], None
    for l in p.stdout.splitlines():
        if l.startswith('E '):
            tag = l[2:]
        elif l.startswith('R '):
            pid = int(l.split()[1])
            if pid != 232:
                out.append(f'{tag}\t{l[2:]}')
    return mode, msbs[0], out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=10)
    ap.add_argument('--chunk', type=int, default=8)
    ap.add_argument('--skip', nargs='*', default=[], help='mode:msb0 tasks already done')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    tasks = [(m, list(range(s, s + a.chunk))) for m in MODES for s in range(0, 128, a.chunk) if f'{m}:{s}' not in a.skip]
    with ThreadPoolExecutor(a.jobs) as ex, open(os.path.join(a.out, 'hits.tsv'), 'a') as f:
        for mode, m0, out in ex.map(lambda t: job(*t), tasks):
            f.write(''.join(o + '\n' for o in out))
            f.flush()
            print(mode, m0, len(out), flush=True)


if __name__ == '__main__':
    main()
