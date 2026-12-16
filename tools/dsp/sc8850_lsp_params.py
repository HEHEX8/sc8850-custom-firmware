#!/usr/bin/env python3
"""Where each insertion-effect parameter lands in the effect DSP: for every EFX type and parameter,
sets values 0 / 64 / 127, dumps the LSP host space (xptrace 'dumplsp': ring 0x00-0x7f, program
slots 0x80-0x1ff) after each, and reports the program slots whose word changes, classified as
coefficient (cc byte), ERAM address (the 3 address-control bits of the six words before an ERAM
access, decoded to the tap in samples) or other. Output: JSON per type / parameter.

    local/venv/bin/python tools/dsp/sc8850_lsp_params.py OUT.json [--jobs 9] [--only 0150,...]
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
import lsp_dis as L  # noqa: E402
import xp_probe as X  # noqa: E402
from sc8850_efx_tables import gs, rom_types  # noqa: E402

VALUES = (0, 64, 127)
SETTLE = 6400


def words(path):
    b = open(path, 'rb').read()
    return [int.from_bytes(b[3 * i:3 * i + 3], 'big') for i in range(len(b) // 3)]


def taps(prog):
    """{slot: (kind, address)} of the ERAM accesses of a program (slot = host address - 0x80)."""
    out = {}
    for pc in range(len(prog)):
        e = L.eram(prog, pc)
        if e:
            out[pc] = (e[0], e[1])
    return out


def job(t):
    d = tempfile.mkdtemp()
    lines = ['wait 3200', gs(0x404122, [1]), gs(0x400300, [t >> 8, t & 0xff]), f'wait {SETTLE * 3}', f"dumplsp {os.path.join(d, 'base')}"]
    for p in range(20):
        for v in VALUES:
            lines += [gs(0x400303 + p, [v]), f'wait {SETTLE}', f"dumplsp {os.path.join(d, f'{p}_{v}')}"]
        lines += [gs(0x400303 + p, [0x40]), f'wait {SETTLE}']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(d, 't')], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    res = {}
    for p in range(20):
        dumps = {v: words(os.path.join(d, f'{p}_{v}')) for v in VALUES if os.path.exists(os.path.join(d, f'{p}_{v}'))}
        if len(dumps) < 3:
            continue
        progs = {v: w[0x80:0x200] for v, w in dumps.items()}
        changed = [k for k in range(0x180) if len({progs[v][k] for v in VALUES}) > 1]
        rings = [k for k in range(0x80) if len({dumps[v][k] for v in VALUES}) > 1]
        if not changed and not rings:
            continue
        tp = {v: taps(progs[v]) for v in VALUES}
        moved = {}
        for slot in tp[0]:
            vals = [tp[v].get(slot, (None, None))[1] for v in VALUES]
            if len(set(vals)) > 1:
                moved['%03x' % slot] = {'kind': tp[0][slot][0], 'samples': vals}
        coef = []
        for k in changed:
            ws = [progs[v][k] for v in VALUES]
            if len({w & 0xffff00 for w in ws}) == 1:
                coef.append({'slot': '%03x' % k, 'cc': [w & 0xff for w in ws]})
        res[p + 1] = {'slots': ['%03x' % k for k in changed], 'eramTaps': moved, 'coefficients': coef, 'ring': ['%02x' % k for k in rings]}
    return t, res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--only')
    a = ap.parse_args()
    types = rom_types()
    if a.only:
        types = [x for x in types if '%04x' % x[0] in a.only.split(',')]
    names = dict(types)
    out = {}
    with ThreadPoolExecutor(a.jobs) as ex:
        for t, res in ex.map(lambda x: job(x[0]), types):
            out['%04x' % t] = {'name': names[t], 'params': res}
            summ = {p: (len(r['slots']), {s: m['samples'] for s, m in r['eramTaps'].items()}, [c['cc'] for c in r['coefficients']][:2]) for p, r in res.items()}
            print('%04x' % t, names[t], summ, flush=True)
    json.dump(out, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
