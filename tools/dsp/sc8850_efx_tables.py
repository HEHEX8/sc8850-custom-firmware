#!/usr/bin/env python3
"""Which ROM tables each insertion-effect parameter uses: for every EFX type and each of its 20 parameters, writes values 0, 8, ... 120, 127 (GS 40 03 03+p, a note sounding, 150 ms each) with xptrace
'readpc' armed on the bus range, and keeps per (type, parameter) the reading instructions whose address depends on the value; types from the data ROM name table (65). Literal-pool reads inside known code (funcmap) are dropped.

    local/venv/bin/python tools/dsp/sc8850_efx_tables.py OUT.json [--lo 220000 --hi 230000] [--jobs 9]
"""
import argparse
import collections
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

ROOT = os.path.join(HERE, '..', '..')
VALUES = tuple(range(0, 128, 8)) + (127,)
SETTLE = 4800        # parameter changes reach the coefficient code 100-150 ms later (deferred update)
def rom_types():
    """(type, name) of the 65 EFX types in the data ROM name table 0x197998 (20 B: MSB, LSB, 0, 0, name 16)."""
    d = open(os.path.join(X.ROMS, 'sc8850_data.bin'), 'rb').read()
    return [((d[0x197998 + 20 * k] << 8) | d[0x197999 + 20 * k], d[0x19799c + 20 * k:0x1979ac + 20 * k].decode().strip()) for k in range(65)]


def gs(addr, data):
    body = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f] + data
    return 'midi f0 41 10 42 12 ' + ' '.join('%02x' % b for b in body) + ' %02x f7' % ((-sum(body)) & 0x7f)


def job(t, lo, hi):
    lines = ['wait 3200', gs(0x400300, [t >> 8, t & 0xff]), gs(0x404122, [1]), 'wait 3200', 'midi 90 3c 64']
    for p in range(20):
        for v in VALUES:
            lines += [f'readpc {lo:x} {hi:x}', gs(0x400303 + p, [v]), f'wait {SETTLE}', f'mark {p} {v}', 'readpc 0 0']
        lines += [gs(0x400303 + p, [0x40]), f'wait {SETTLE}']
    tr = tempfile.mktemp()
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    res, key = collections.defaultdict(list), None
    for l in open(tr):
        if l.startswith('#') and ' mark ' in l:
            key = tuple(int(x) for x in l.split()[-2:])
        elif l.startswith('P ') and key is not None:
            _, a, pc, n = l.split()
            res[key].append((int(a, 16), int(pc, 16), int(n)))
    os.remove(tr)
    return t, res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--lo', default='220000')
    ap.add_argument('--hi', default='230000')
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--only', help='comma-separated hex types')
    a = ap.parse_args()
    lo, hi = int(a.lo, 16), int(a.hi, 16)
    funcs = json.load(open(os.path.join(ROOT, 'local', 'analysis', 'funcmap.json')))['functions']
    code = [(int(f['addr'], 16), int(f['end'], 16)) for f in funcs]

    def in_code(x):
        return any(s <= x <= e + 0x80 for s, e in code)     # +0x80: the literal pool after a function

    types = rom_types()
    names = dict(types)
    if a.only:
        types = [t for t in types if '%04x' % t[0] in a.only.split(',')]
    out = {}
    with ThreadPoolExecutor(a.jobs) as ex:
        for t, res in ex.map(lambda t: job(t[0], lo, hi), types):
            name = names[t]
            per = {}
            for p in range(20):
                pcs = collections.defaultdict(dict)
                for v in VALUES:
                    for a_, pc, n in res.get((p, v), []):
                        if not in_code(a_) and not (0x226e00 <= a_ < 0x227400) and a_ < 0x22f448:   # EFX type table walk, LSP directory
                            pcs[pc].setdefault(v, []).append(a_)
                dep = {pc: d for pc, d in pcs.items() if len({tuple(sorted(x)) for x in d.values()}) >= 3}
                if dep:
                    per[p] = {'%x' % pc: {str(v): ['%x' % x for x in sorted(ads)] for v, ads in d.items()} for pc, d in dep.items()}
            out['%04x' % t] = {'name': name, 'params': per}
            print('%04x' % t, name, {p + 1: sorted({min(min(a) for a in d.values()) for d in v.values()})[:3] for p, v in per.items()}, flush=True)
    json.dump(out, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
