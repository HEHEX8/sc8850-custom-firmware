#!/usr/bin/env python3
"""Order-dependence check of the insertion EFX parameters (bug hunt): for each EFX type, sets all 20 parameters to
spread values P (only the parameters its panel page documents, inside each one's range from the display strings),
then changes one parameter B at a time to another value (setting the previous one back), dumping the
LSP program after each; compares every dump with a fresh run that sets P with B's new value from the start. A
difference means a parameter's DSP state depends on what was sent before it.

    local/venv/bin/python tools/bughunt/sc8850_efx_order_check.py OUT.json [--jobs 9] [--only 0100,...]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_efx_tables import gs, rom_types  # noqa: E402

SETTLE = 6400
P = [(17 + 37 * k) % 128 for k in range(20)]          # spread starting values
Q = [(P[k] + 64) % 128 for k in range(20)]            # the changed values
DISPLAY = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'local', 'definitions', 'efx_panel_display.json')


PROGRAM = os.path.join(os.path.dirname(DISPLAY), 'sc8850_program.json')


def ranges(t):
    """Per SysEx parameter (40 03 03 + p) of type t: the largest value it accepts, from the panel display strings of
    its page entry as (lowest, highest) (the display stops changing outside them), or None when the type's page has no such parameter
    (undocumented for this type; left at its default)."""
    d = json.load(open(DISPLAY))
    e = next((v for v in d.values() if (v['msb'] << 8 | v['lsb']) == t), None)
    page = next((x for x in json.load(open(PROGRAM))['effectTypes'] if x.get('type') == f'{t:04X}'), None)
    names = {int(q['address'], 16): q['name'].replace(' ', '').lower() for q in (page or {}).get('params', [])}
    labels = [re.sub(r'[:\[].*', '', x[0]).strip().lstrip('+#').replace(' ', '').lower() for x in (e or {}).get('params', [])]
    out = []
    for p in range(20):
        a = 0x400303 + p
        if a not in names or not e or names[a] not in labels:   # matched by name: some pages list only part of a type
            out.append(None)
            continue
        s = e['params'][labels.index(names[a])]
        if len(s) != 128:
            out.append((0, 127))
            continue
        hi = 127
        while hi > 0 and s[hi - 1] == s[hi]:
            hi -= 1
        lo = 0
        while lo < hi and s[lo + 1] == s[lo]:
            lo += 1
        if hi - lo == 24 and 'dB' in s[lo] and 'dB' in s[hi]:
            lo, hi = 52, 76                          # the display lists are panel values; -12..+12 dB gains are SysEx 34H-4CH
        out.append((lo, hi))
    return out


def values(t):
    """Starting and changed values per parameter; None for the ones the type does not document."""
    r = ranges(t)
    p, q = [], []
    for v, m in zip(P, r):
        if m is None:
            p.append(None)
            q.append(None)
            continue
        lo, hi = m
        n = hi - lo + 1
        a = lo + v % n
        p.append(a)
        q.append(None if n == 1 else lo + (a - lo + max(1, n // 2)) % n)
    return p, q


def prog(path):
    b = open(path, 'rb').read()
    return [int.from_bytes(b[3 * a:3 * a + 3], 'big') for a in range(0x80, 0x200)]


def run(t, steps, dumps, tmp):
    lines = ['wait 3200', gs(0x400300, [t >> 8, t & 0xff]), gs(0x404122, [1]), 'wait 9600']
    for kind, x in steps:
        if kind == 'set':
            p, v = x
            lines += [gs(0x400303 + p, [v]), 'wait 800']
        else:
            lines += [f'wait {SETTLE}', f'dumplsp {tmp}_{x}']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tmp + '.t'], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    out = {}
    for x in dumps:
        out[x] = prog(f'{tmp}_{x}')
        os.remove(f'{tmp}_{x}')
    return out


def check_type(t, name, tmpd):
    P, Q = values(t)
    tmp = os.path.join(tmpd, f'{t:04x}')
    use = [p for p in range(20) if P[p] is not None]
    change = [b for b in use if Q[b] is not None]
    steps = [('set', (p, P[p])) for p in use]
    for b in change:
        steps += [('set', (b, Q[b])), ('dump', b), ('set', (b, P[b]))]
    seq = run(t, steps, change, tmp + 's')
    res = []
    for b in change:
        vals = list(P)
        vals[b] = Q[b]
        ref = run(t, [('set', (p, vals[p])) for p in use] + [('dump', b)], [b], tmp + f'r{b}')[b]
        d = [(0x0a + i - 0x0a, seq[b][i], ref[i]) for i in range(len(ref)) if seq[b][i] != ref[i]]
        if d:
            res.append({'param': b, 'n': len(d), 'slots': [f'{s:03x}: {x:06x}/{y:06x}' for s, x, y in d[:10]]})
    return t, name, res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--only')
    a = ap.parse_args()
    types = [(t, n) for t, n in rom_types() if t != 0]
    if a.only:
        keep = {int(x, 16) for x in a.only.split(',')}
        types = [x for x in types if x[0] in keep]
    tmpd = tempfile.mkdtemp()
    out = {}
    with ThreadPoolExecutor(a.jobs) as ex:
        for t, name, res in ex.map(lambda x: check_type(x[0], x[1], tmpd), types):
            out[f'{t:04x}'] = {'name': name, 'orderDependent': res}
            if res:
                print(f'{t:04x} {name}: params {[r["param"] for r in res]} e.g. {res[0]["slots"][:3]}', flush=True)
    json.dump(out, open(a.out, 'w'), indent=1)
    print(f'{len(types)} types, {sum(1 for v in out.values() if v["orderDependent"])} with order-dependent parameters')


if __name__ == '__main__':
    main()
