#!/usr/bin/env python3
"""Exhaustive SysEx parameter sweep: writes every value to every parameter ID (local/definitions/
rom_param_ids.json; 1-byte parameters 0-127, wider ones a set of edge patterns) and asks the
firmware (xptrace 'rangescan') whether that parameter is then outside its own range on any
sub-number. Hits go to OUT/hits.tsv as 'pid address bytes<TAB>R pid sub value lo hi'.

    local/venv/bin/python tools/bughunt/sc8850_param_sweep.py OUT [--jobs 2] [--mode gs]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_fuzz import MODES, roland  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
PIDS = json.load(open(os.path.join(ROOT, 'local', 'definitions', 'rom_param_ids.json')))
WIDE = [0x00, 0x01, 0x08, 0x0f, 0x10, 0x3f, 0x40, 0x7f]
SKIP = {0x00007f, 0x40007f}     # system / GS reset


def values(size):
    if size == 1:
        return [[v] for v in range(128)]
    out = []
    for a in WIDE:
        for b in WIDE:
            out.append(([a, b] + [b] * (size - 2))[:size])
    return out


def job(mode, pids):
    lines = ['wait 3200']
    for p in pids:
        addr = int(p['address'], 16)
        if addr in SKIP:
            continue
        lines += ['midi ' + MODES[mode], 'wait 3200']
        for v in values(p['size']):
            lines += ['midi ' + roland(addr, v), 'wait 64', f"echo {p['id']} {p['address']} {' '.join('%02x' % b for b in v)}",
                      f"rangescan {p['id']} {p['id']} 0 63"]
    tr = tempfile.mktemp()
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    if os.path.exists(tr):
        os.remove(tr)
    out, tag = [], None
    for l in r.stdout.splitlines():
        if l.startswith('E '):
            tag = l[2:]
        elif l.startswith('R '):
            out.append(f'{tag}\t{l}')
    return pids[0]['id'], out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=2)
    ap.add_argument('--mode', default='gs')
    ap.add_argument('--chunk', type=int, default=48)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    chunks = [PIDS[i:i + a.chunk] for i in range(0, len(PIDS), a.chunk)]
    with ThreadPoolExecutor(a.jobs) as ex, open(os.path.join(a.out, f'hits_{a.mode}.tsv'), 'w') as f:
        for p0, out in ex.map(lambda c: job(a.mode, c), chunks):
            f.write(''.join(o + '\n' for o in out))
            f.flush()
            print(p0, len(out), flush=True)


if __name__ == '__main__':
    main()
