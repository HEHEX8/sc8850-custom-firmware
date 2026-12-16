#!/usr/bin/env python3
"""Order-dependence check of the GS system effect parameters (bug hunt, the kind of bug #20 was): for every pair of
parameters (A, B), sets A then B and B then A (each value away from its default), lets the firmware settle, dumps both
XP effect DSPs (xptrace dumpxpdsp 0 / 1: PRAM, CRAM, IRAM3) and reports pairs whose final DSP state depends on the
order. Macros (they set the other parameters by design) are only used as the second parameter's partner when asked.

    local/venv/bin/python tools/bughunt/sc8850_order_check.py OUT.json [--jobs 9] [--with-macros]
"""
import argparse
import itertools
import json
import os
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

# GS address (40 01 xx / 40 02 xx), name, value to use (away from the GS default)
PARAMS = [
    (0x400131, 'Reverb Character', 2), (0x400132, 'Reverb Pre-LPF', 5), (0x400133, 'Reverb Level', 100), (0x400134, 'Reverb Time', 30),
    (0x400135, 'Reverb Delay Feedback', 60), (0x400137, 'Reverb Pre-Delay', 50),
    (0x400139, 'Chorus Pre-LPF', 5), (0x40013a, 'Chorus Level', 100), (0x40013b, 'Chorus Feedback', 90), (0x40013c, 'Chorus Delay', 100),
    (0x40013d, 'Chorus Rate', 90), (0x40013e, 'Chorus Depth', 100), (0x40013f, 'Chorus Send To Reverb', 80), (0x400140, 'Chorus Send To Delay', 80),
    (0x400151, 'Delay Pre-LPF', 5), (0x400152, 'Delay Time Center', 40), (0x400153, 'Delay Time Ratio Left', 10), (0x400154, 'Delay Time Ratio Right', 20),
    (0x400155, 'Delay Level Center', 60), (0x400156, 'Delay Level Left', 60), (0x400157, 'Delay Level Right', 60), (0x400158, 'Delay Level', 100),
    (0x400159, 'Delay Feedback', 90), (0x40015a, 'Delay Send To Reverb', 80),
    (0x400200, 'EQ Low Freq', 1), (0x400201, 'EQ Low Gain', 70), (0x400202, 'EQ High Freq', 1), (0x400203, 'EQ High Gain', 58),
]
MACROS = [(0x400130, 'Reverb Macro', 3), (0x400138, 'Chorus Macro', 6), (0x400150, 'Delay Macro', 3)]
SETTLE = 9600


def gs(a, v):
    return 'midi ' + X.gs(bytes([(a >> 16) & 0x7f, (a >> 8) & 0x7f, a & 0x7f]), bytes([v])).hex(' ')


def state(seq, tmp):
    lines = ['wait 3200']
    for a, v in seq:
        lines += [gs(a, v), 'wait 1600']
    lines += [f'wait {SETTLE}', f'dumpxpdsp 0 {tmp}.0', f'dumpxpdsp 1 {tmp}.1']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tmp + '.t'], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    out = []
    for c in (0, 1):
        b = open(f'{tmp}.{c}', 'rb').read()
        out.append((struct.unpack('>288I', b[:1152]), struct.unpack('>288H', b[1152:1728]), struct.unpack('>64I', b[1728:1984])))
        os.remove(f'{tmp}.{c}')
    return out


def diff(s1, s2):
    d = []
    for c in (0, 1):
        for k, name in enumerate(('PRAM', 'CRAM', 'IRAM3')):
            for i, (x, y) in enumerate(zip(s1[c][k], s2[c][k])):
                if x != y:
                    d.append(f'chip{c} {name}[{i:#x}] {x:#x}/{y:#x}')
    return d


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--with-macros', action='store_true')
    a = ap.parse_args()
    params = PARAMS + (MACROS if a.with_macros else [])
    pairs = list(itertools.combinations(range(len(params)), 2))
    tmpd = tempfile.mkdtemp()

    def job(ij):
        i, j = ij
        (pa, na, va), (pb, nb, vb) = params[i], params[j]
        tmp = os.path.join(tmpd, f'{i}_{j}')
        s_ab = state([(pa, va), (pb, vb)], tmp)
        s_ba = state([(pb, vb), (pa, va)], tmp)
        return na, nb, diff(s_ab, s_ba)
    found = []
    with ThreadPoolExecutor(a.jobs) as ex:
        for na, nb, d in ex.map(job, pairs):
            if d:
                found.append({'A': na, 'B': nb, 'diffs': d[:12], 'n': len(d)})
                print(f'{na} <-> {nb}: {len(d)} differences, e.g. {d[:3]}', flush=True)
    json.dump(found, open(a.out, 'w'), indent=1)
    print(f'{len(pairs)} pairs, {len(found)} order-dependent')


if __name__ == '__main__':
    main()
