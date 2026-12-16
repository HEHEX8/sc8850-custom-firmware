#!/usr/bin/env python3
"""Reset completeness check (bug hunt, the kind of bug candidate #5 was): reads every parameter's value with the
firmware's own getter (xptrace 'rangescan ... all', parts 0-15) right after power-on, then moves every one-byte
parameter of the parameter ID table away from its power-on value (system, patch common, every part 0-15, drum setup
key 0), sends a reset (GS reset, GM1 / GM2 System On, XG System On, or none) and reads everything again; reports the
parameters that the reset does not bring back to their power-on value.

    local/venv/bin/python tools/bughunt/sc8850_reset_check.py OUT.json [--jobs 5]

Parameters that a reset is not meant to touch (the 00 01 xx port settings, user memory, the system mode itself) show
up too and are sorted out by hand; 'none' (no reset) shows which values the change step reached at all.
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
RESETS = {'GS reset': 'f0 41 10 42 12 40 00 7f 00 41 f7', 'GM1 System On': 'f0 7e 7f 09 01 f7',
          'GM2 System On': 'f0 7e 7f 09 03 f7', 'XG System On': 'f0 43 10 4c 00 00 7e 00 f7', 'none': None}
SKIP_ADDR = {'00007F', '40007F'}                    # the mode set / GS reset addresses themselves
PART_BLOCK = [1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 10, 11, 12, 13, 14, 15]   # sub (part 0-15) -> 40 1x block nibble


def sx(addr, v):
    b = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f, v]
    return 'midi ' + bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + b + [(-sum(b)) & 0x7f, 0xF7]).hex(' ')


def scan(lines):
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'], input='\n'.join(['writes 0', 'wait 48000'] + lines +
                                                                              ['wait 32000'] + SCAN) + '\n',
                       text=True, capture_output=True, timeout=1200)
    out = {}
    for l in p.stdout.splitlines():
        if l.startswith('R '):
            f = l.split()
            out[(int(f[1]), int(f[2]))] = (int(f[3]), int(f[4]), int(f[5]))
    return out


def change_lines(ids, base):
    lines = []
    for e in ids:
        if e['size'] != 1 or e['address'] in SKIP_ADDR:
            continue
        a = int(e['address'], 16)
        subs = range(16) if e['scope'] == 2 else [0]
        for sub in subs:
            c = base.get((e['id'], sub))
            if not c or c[1] == c[2]:
                continue
            v, lo, hi = c
            alt = lo + (v - lo + max(1, (hi - lo + 1) // 3)) % (hi - lo + 1)
            if alt > 127:
                continue
            addr = a
            if e['scope'] == 2:
                if e['address'].endswith('15'):        # Use For Rhythm Part would turn parts into drum parts
                    continue
                addr = (a & 0xff00ff) | ((a & 0x00f000) | (PART_BLOCK[sub] << 8))
            lines += [sx(addr, alt), 'wait 160']
    return lines


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=5)
    a = ap.parse_args()
    ids = json.load(open('local/definitions/rom_param_ids.json'))
    names = {e['id']: (e['address'], e.get('panelNames', [])) for e in ids}
    power = scan([])
    change = change_lines(ids, power)
    print(f'{len(change) // 2} parameter writes before each reset')

    def job(r):
        msg = RESETS[r]
        after = scan(change + ['wait 3200'] + (['midi ' + msg] if msg else []))
        diff = sorted((k, power[k][0], after[k][0]) for k in power if k in after and after[k][0] != power[k][0])
        return r, diff
    res = {}
    with ThreadPoolExecutor(a.jobs) as ex:
        for r, diff in ex.map(job, RESETS):
            byid = {}
            for (pid, sub), x, y in diff:
                byid.setdefault(pid, []).append((sub, x, y))
            res[r] = {str(pid): {'address': names.get(pid, ('?',))[0], 'panel': names.get(pid, ('', []))[1],
                                 'parts': [f'{s}: {x}->{y}' for s, x, y in v]} for pid, v in sorted(byid.items())}
            print(f'{r}: {len(byid)} parameters not back to the power-on value', flush=True)
    json.dump(res, open(a.out, 'w'), indent=1, ensure_ascii=False)


if __name__ == '__main__':
    main()
