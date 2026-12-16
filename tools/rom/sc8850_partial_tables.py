#!/usr/bin/env python3
"""Which firmware table each partial parameter uses: patches Piano 1 (4-partial tone record 0, data ROM
0xa5100; only partial 1 enabled) so that one partial byte takes several values, boots, plays a note,
and records which addresses of the internal ROM tables (0x3800-0x5f00) and the data ROM curve tables
(0x12646e-0x12906e) are read, keeping the reading instructions whose address depends on the value.

    local/venv/bin/python tools/rom/sc8850_partial_tables.py OUT.json [--jobs 9]
"""
import argparse
import collections
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

RECORD = 0xa5100            # Piano 1 (4-partial tones, 0x1e8 bytes: header 0x30, partials at +0x30 +0x9e +0x10c +0x17a)
P1 = RECORD + 0x30
VALUES = (0, 16, 40, 64, 90, 127)
RANGES = [(0x3800, 0x5f00), (0xe2646e, 0xe2906e)]


def run(off, v):
    lines = [f'rompatch {RECORD + 0x24:x} 80 00 00 00', f'rompatch {P1 + off:x} {v:02x}', 'wait 3200']
    out = []
    for lo, hi in RANGES:
        pass
    lo, hi = RANGES[0]
    lines += ['midi c0 01', 'wait 640', f'readpc {lo:x} {hi:x}', 'midi c0 00', 'wait 640', 'midi 90 3c 64', 'wait 9600',
              'midi 80 3c 00', 'wait 9600', 'mark int', 'readpc 0 0']
    lo, hi = RANGES[1]
    lines += ['midi c0 01', 'wait 640', f'readpc {lo:x} {hi:x}', 'midi c0 00', 'wait 640', 'midi 90 3c 64', 'wait 9600',
              'midi 80 3c 00', 'wait 9600', 'mark data', 'readpc 0 0']
    tr = tempfile.mktemp()
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    if os.path.exists(tr):
        out = [(int(l.split()[1], 16), l.split()[2]) for l in open(tr) if l.startswith('P ')]
        os.remove(tr)
    return off, v, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=9)
    a = ap.parse_args()
    tasks = [(o, v) for o in range(0x6e) for v in VALUES]
    res = collections.defaultdict(dict)
    with ThreadPoolExecutor(a.jobs) as ex:
        for off, v, out in ex.map(lambda t: run(*t), tasks):
            res[off][v] = out
    result = {}
    for off in range(0x6e):
        pcs = collections.defaultdict(dict)
        for v in VALUES:
            for ad, pc in res[off].get(v, []):
                pcs[pc].setdefault(v, set()).add(ad)
        dep = {pc: d for pc, d in pcs.items() if len({tuple(sorted(x)) for x in d.values()}) >= 3}
        if dep:
            result['%02x' % off] = {pc: {str(v): ['%x' % x for x in sorted(s)][:8] for v, s in d.items()} for pc, d in dep.items()}
            print('%02x' % off, {pc: '%x..%x' % (min(min(s) for s in d.values()), max(max(s) for s in d.values())) for pc, d in dep.items()}, flush=True)
    json.dump(result, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
