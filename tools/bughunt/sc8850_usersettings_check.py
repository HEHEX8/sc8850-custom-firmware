#!/usr/bin/env python3
"""User Settings round-trip check (bug hunt): the manual (p.137-138) says WRITE in the EDIT ALL screen saves every sound
parameter except the user instruments / drums and the system (utility) parameters, and LOAD (or power-on with
Startup = User) brings them back. Moves every one-byte parameter of the parameter ID table away from its power-on value
(as tools/bughunt/sc8850_reset_check.py does), writes the User Settings from the panel, and compares the firmware's own
getter values (rangescan all, parts 0-15) in four runs:
  changed        right after the changes
  reset          WRITE, GS reset                         (control: what the reset alone puts back)
  load           WRITE, GS reset, LOAD (SHIFT + DRUM, ENTER)
  boot           WRITE, Startup = User saved in UTIL SYSTEM, reboot
Reports the parameters whose value after 'load' / 'boot' differs from 'changed'.

    local/venv/bin/python tools/bughunt/sc8850_usersettings_check.py OUT.json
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
from sc8850_reset_check import RESETS, SCAN, change_lines, scan  # noqa: E402
from sc8850_ui import BTN, SR  # noqa: E402


def press(*names, hold=0.1, after=0.4):
    """Buttons down at the same instant (ALL / UTIL need it), up in reverse."""
    return [f'button {BTN[n]} 1' for n in names] + [f'wait {int(hold * SR)}'] + \
           [f'button {BTN[n]} 0' for n in reversed(names)] + [f'wait {int(after * SR)}']


WRITE = press('Edit') + press('PartLeft', 'PartRight') + press('F2') + press('Enter') + ['wait 96000'] + press('Exit') + press('Exit')
LOAD = press('Shift', 'Drum') + press('Enter') + ['wait 96000'] + press('Exit')
STARTUP_USER = press('Edit', 'PartLeft') + press('F1') + press('Variation') * 4 + press('Inc') + press('Enter') + ['wait 64000'] + press('Exit')
GSR = 'midi ' + RESETS['GS reset']


def run_scan(lines):
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'], input='\n'.join(['writes 0', 'wait 48000'] + lines + ['wait 32000'] + SCAN) + '\n',
                       text=True, capture_output=True, timeout=1800)
    out = {}
    for l in p.stdout.splitlines():
        if l.startswith('R '):
            f = l.split()
            out[(int(f[1]), int(f[2]))] = int(f[3])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    a = ap.parse_args()
    ids = json.load(open('local/definitions/rom_param_ids.json'))
    names = {e['id']: e['address'] for e in ids}
    power = scan([])
    change = change_lines(ids, power) + ['wait 3200']
    runs = {'changed': change, 'reset': change + WRITE + [GSR, 'wait 9600'],
            'load': change + WRITE + [GSR, 'wait 9600'] + LOAD,
            'boot': change + WRITE + STARTUP_USER + ['reboot', 'wait 160000']}
    with ThreadPoolExecutor(4) as ex:
        res = dict(zip(runs, ex.map(run_scan, runs.values())))
    base = res['changed']
    pw = {k: v[0] for k, v in power.items()}
    moved = {k for k in base if pw.get(k) != base[k]}
    out = {'moved': len(moved)}
    for r in ('reset', 'load', 'boot'):
        diff = sorted((k, base[k], res[r].get(k)) for k in base if res[r].get(k) != base[k])
        byid = {}
        for (pid, sub), x, y in diff:
            byid.setdefault(pid, []).append(f'{sub}: {x}->{y}' + (' (power-on value)' if y == pw.get((pid, sub)) else ''))
        out[r] = {str(pid): {'address': names.get(pid, '?'), 'parts': v} for pid, v in byid.items()}
        print(f'{r}: {len(byid)} parameters differ from the changed state ({len(diff)} values)', flush=True)
    json.dump(out, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
