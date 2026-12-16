#!/usr/bin/env python3
"""Parameter side-effect check (bug hunt, the kind of bug #17 was): for every one-byte SysEx parameter in the
firmware's parameter ID table (local/definitions/rom_param_ids.json), sends one value away from its current one and
reads every parameter's value back with the firmware's own getter (xptrace 'rangescan ... all': 0x296d52 value,
0x297ce4 range) for parts 0-15; reports the other parameters whose values changed. With --resend each parameter gets its current value
(no change), which catches handlers with side effects on a resend (#17: Use For Rhythm Part = OFF resetting Assign Mode). Expected dependencies (macros,
modes, resets) show up too and are sorted out by hand.

    local/venv/bin/python tools/bughunt/sc8850_clobber_check.py OUT.json [--jobs 9] [--only 230,231]
"""
import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

SCAN = ['rangescan 0 400 0 15 all', 'rangescan 900 930 0 0 all']
SKIP_ADDR = {'00007F', '40007F', '400004', '400005', '400006', '400000'}   # mode set, GS reset, master tune/volume ...


def gs(addr, v):
    b = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f, v]
    model = 0x42
    return 'midi ' + bytes([0xF0, 0x41, 0x10, model, 0x12] + b + [(-sum(b)) & 0x7f, 0xF7]).hex(' ')


def scan(extra):
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'], input='\n'.join(['writes 0', 'wait 48000'] + extra +
                                                                              ['wait 9600'] + SCAN) + '\n',
                       text=True, capture_output=True, timeout=600)
    out = {}
    for l in p.stdout.splitlines():
        if l.startswith('R '):
            f = l.split()
            out[(int(f[1]), int(f[2]))] = (int(f[3]), int(f[4]), int(f[5]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--only')
    ap.add_argument('--resend', action='store_true', help='send each parameter its current value (no change) instead')
    ap.add_argument('--prefix-alt', action='store_true', help='first move every parameter of part 0 away from its default (the state #17 needs)')
    a = ap.parse_args()
    ids = json.load(open('local/definitions/rom_param_ids.json'))
    prefix = []
    if a.prefix_alt:
        b0 = scan([])
        for e in ids:
            c = b0.get((e['id'], 0))
            if e['size'] == 1 and e['address'] not in SKIP_ADDR and e['scope'] == 2 and c and c[1] != c[2]:
                v, lo, hi = c
                alt = lo + (v - lo + max(1, (hi - lo + 1) // 3)) % (hi - lo + 1)
                if e['address'].endswith('15'):      # Use For Rhythm Part: keep the part a normal part
                    continue
                prefix.append(gs(int(e['address'], 16), alt))
    base = scan(prefix)
    todo = []
    for e in ids:
        if e['size'] != 1 or e['address'] in SKIP_ADDR:
            continue
        if a.only and str(e['id']) not in a.only.split(','):
            continue
        cur = base.get((e['id'], 0))
        if not cur:
            continue
        v, lo, hi = cur
        if lo == hi and not a.resend:
            continue
        new = v if a.resend else (hi if v != hi else lo)
        todo.append((e, new))

    def job(t):
        e, new = t
        after = scan(prefix + [gs(int(e['address'], 16), max(0, min(127, new)))])
        changed = sorted((k, base[k][0], after[k][0]) for k in base if k in after and after[k][0] != base[k][0])
        own = [c for c in changed if c[0][0] == e['id']]
        other = [c for c in changed if c[0][0] != e['id']]
        return e, new, own, other
    res = []
    with ThreadPoolExecutor(a.jobs) as ex:
        for e, new, own, other in ex.map(job, todo):
            r = {'id': e['id'], 'address': e['address'], 'scope': e['scope'], 'sent': new,
                 'ownChanged': [f'{k[0]}/{k[1]} {x}->{y}' for k, x, y in own][:4],
                 'others': [f'{k[0]}/{k[1]} {x}->{y}' for k, x, y in other]}
            res.append(r)
            if other:
                print(f"pid {e['id']} ({e['address']}) = {new}: own {r['ownChanged'][:2]}  others {len(other)}: {r['others'][:6]}", flush=True)
    json.dump(res, open(a.out, 'w'), indent=1)
    print(f'{len(res)} parameters sent, {sum(1 for r in res if r["others"])} changed other parameters')


if __name__ == '__main__':
    main()
