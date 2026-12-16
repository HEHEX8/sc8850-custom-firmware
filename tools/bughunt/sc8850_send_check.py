#!/usr/bin/env python3
"""Individual data send check (bug hunt): [DEC]+[INC] sends the parameter under the cursor as a GS DT1 message
(manual p.135-136, edit / edit all / drum / effects screens). Moves every one-byte parameter of part A01 and the system
away from its power-on value (as tools/bughunt/sc8850_reset_check.py does), then on every tab of those screens sends
each item in turn (send, cursor down, ...) and checks each message captured from MIDI OUT: checksum, an address the
parameter ID table knows, and for one-byte parameters the value against the firmware's getter (rangescan all).

    local/venv/bin/python tools/bughunt/sc8850_send_check.py OUT.json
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
from sc8850_reset_check import PART_BLOCK, SCAN, change_lines, scan  # noqa: E402
from sc8850_ui import BTN, SR  # noqa: E402


def press(*names, hold=0.1, after=0.3):
    return [f'button {BTN[n]} 1' for n in names] + [f'wait {int(hold * SR)}'] + \
           [f'button {BTN[n]} 0' for n in reversed(names)] + [f'wait {int(after * SR)}']


def tabs():
    out = {}
    for page, keys in enumerate([('EFFECT', 'EDIT', 'MODIFY'), ('S.TUNE', 'MOD', 'BEND'), ('CAF', 'CC1', 'U.INST')]):
        for k, name in enumerate(keys):
            out['edit ' + name] = press('Edit') + press('F4') * page + press(f'F{k + 1}')
    out['editall EDIT'] = press('PartLeft', 'PartRight') + press('Edit') + press('F1')
    out['drum EDIT'] = press('Drum') + press('F1')
    for page, keys in enumerate([('REVERB', 'CHORUS', 'DELAY'), ('EQ', 'EFX', 'CTRL')]):
        for k, name in enumerate(keys):
            out['effects ' + name] = press('Effects') + press('F4') * page + press(f'F{k + 1}')
    return out


def lookup(ids, addr):
    """Parameter ID entry for a message address, and its sub (part 0-15 or drum key)."""
    by = {int(e['address'], 16): e for e in ids if e['address'] != 'FFFFFF'}
    if addr in by and by[addr]['scope'] in (0, 1, 3):
        return by[addr], 0
    if addr >> 16 == 0x40 and (addr >> 12) & 0xf in (1, 2, 4):
        blk = (addr >> 8) & 0xf
        e = by.get(addr & 0xfff0ff)
        if e and e['scope'] == 2:
            return e, PART_BLOCK.index(blk)
    if addr >> 16 == 0x41:
        e = by.get(addr & 0xffff00)
        if e and e['scope'] == 4:
            return e, addr & 0x7f
    return by.get(addr), 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    a = ap.parse_args()
    ids = json.load(open('local/definitions/rom_param_ids.json'))
    power = scan([])
    change = [l for l in change_lines(ids, power)] + ['wait 3200']
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'], input='\n'.join(['writes 0', 'wait 48000'] + change + ['wait 32000'] + SCAN) + '\n',
                       text=True, capture_output=True)
    vals = {(int(l.split()[1]), int(l.split()[2])): int(l.split()[3]) for l in p.stdout.splitlines() if l.startswith('R ')}

    def run(item):
        name, path = item
        n = 32 if name.startswith('drum') else 20
        lines = ['writes 0', 'wait 48000'] + change + ['wait 9600'] + path
        for _ in range(n):
            lines += press('Dec', 'Inc', after=0.15) + press('Variation', after=0.15)
        tr = tempfile.mktemp()
        subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines + ['wait 9600', 'midiout']) + '\n', text=True, capture_output=True)
        msgs = [bytes.fromhex(''.join(l.split()[3:])) for l in open(tr) if l.startswith('MU')]
        os.remove(tr)
        return name, msgs

    out, problems = {}, []
    with ThreadPoolExecutor(7) as ex:
        for name, msgs in ex.map(run, tabs().items()):
            rows, seen = [], set()
            for m in msgs:
                if m in seen:
                    continue
                seen.add(m)
                row = {'msg': m.hex(' ')}
                if m[:5] != bytes([0xf0, 0x41, 0x10, 0x42, 0x12]) or m[-1] != 0xf7:
                    row['problem'] = 'not a GS DT1 message'
                else:
                    body = m[5:-2]
                    if (sum(body) + m[-2]) & 0x7f:
                        row['problem'] = 'checksum'
                    addr = int.from_bytes(body[:3], 'big')
                    e, sub = lookup(ids, addr)
                    if not e:
                        row['problem'] = 'address not in the parameter ID table'
                    else:
                        row['id'], row['sub'] = e['id'], sub
                        if e['size'] == 1 and len(body) == 4:
                            have = vals.get((e['id'], sub))
                            row['value'], row['getter'] = body[3], have
                            if have is not None and have != body[3]:
                                row['problem'] = f'value {body[3]} but the getter says {have}'
                if 'problem' in row:
                    problems.append((name, row))
                rows.append(row)
            out[name] = rows
            print(f'{name}: {len(rows)} distinct messages, {sum("problem" in r for r in rows)} problems', flush=True)
    json.dump({'tabs': out, 'problems': problems}, open(a.out, 'w'), indent=1)
    for name, row in problems:
        print(name, row)


if __name__ == '__main__':
    main()
