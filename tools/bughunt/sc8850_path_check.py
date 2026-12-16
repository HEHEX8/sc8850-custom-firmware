#!/usr/bin/env python3
"""Control-path equivalence check (bug hunt): the GS NRPNs and the SysEx parameters they stand for should leave the
same stored value. For each pair (part NRPN 01 08 / 09 / 0A / 20 / 21 / 63 / 64 / 66 = 40 1x 30-37; drum NRPN
18 / 1A / 1C / 1D / 1E / 1F rr = 41 m 01 / 02 / 04 / 05 / 06 / 09 rr) and data value 0-127, sends the NRPN on
channel 1 / 10 and, in a separate run, the SysEx, then reads the stored value with the firmware's getter (xptrace
'rangescan ... all'). Reports the values where the two paths differ.

    local/venv/bin/python tools/bughunt/sc8850_path_check.py OUT.json [--jobs 9] [--step 1]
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

KEY = 38                                  # drum key for the per-key parameters (snare on the GS standard map)
PART = [('Vib Rate', (0x01, 0x08), 0x401130, 234), ('Vib Depth', (0x01, 0x09), 0x401131, 235),
        ('Vib Delay', (0x01, 0x0A), 0x401137, 241), ('Cutoff', (0x01, 0x20), 0x401132, 236),
        ('Resonance', (0x01, 0x21), 0x401133, 237), ('Attack', (0x01, 0x63), 0x401134, 238),
        ('Decay', (0x01, 0x64), 0x401135, 239), ('Release', (0x01, 0x66), 0x401136, 240)]
DRUM = [('Drum Pitch', 0x18, 0x410100, 347), ('Drum Level', 0x1A, 0x410200, 348), ('Drum Pan', 0x1C, 0x410400, 350),
        ('Drum Reverb', 0x1D, 0x410500, 351), ('Drum Chorus', 0x1E, 0x410600, 352), ('Drum Delay', 0x1F, 0x410900, 355)]


def sx(addr, v):
    b = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f, v]
    return 'midi ' + bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + b + [(-sum(b)) & 0x7f, 0xF7]).hex(' ')


def read(lines, pid, sub):
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'],
                       input='\n'.join(['writes 0', 'wait 48000'] + lines + ['wait 6400', f'rangescan {pid} {pid} {sub} {sub} all']) + '\n',
                       text=True, capture_output=True, timeout=300)
    for l in p.stdout.splitlines():
        if l.startswith('R '):
            return int(l.split()[3])
    return None


def nrpn(ch, msb, lsb, v):
    return [f'midi {0xb0 | ch:02x} 63 {msb:02x}', f'midi {0xb0 | ch:02x} 62 {lsb:02x}', f'midi {0xb0 | ch:02x} 06 {v:02x}',
            f'midi {0xb0 | ch:02x} 65 7f', f'midi {0xb0 | ch:02x} 64 7f']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--step', type=int, default=1)
    a = ap.parse_args()
    jobs = []
    for name, (m, l), addr, pid in PART:
        for v in range(0, 128, a.step):
            jobs.append((name, nrpn(0, m, l, v), [sx(addr, v)], pid, 0, v))
    for name, m, addr, pid in DRUM:
        for v in range(0, 128, a.step):
            jobs.append((name, nrpn(9, m, KEY, v), [sx(addr | KEY, v)], pid, KEY, v))

    def job(j):
        name, viaN, viaS, pid, sub, v = j
        return name, v, read(viaN, pid, sub), read(viaS, pid, sub)
    res = {}
    with ThreadPoolExecutor(a.jobs) as ex:
        for name, v, n, s in ex.map(job, jobs):
            res.setdefault(name, []).append((v, n, s))
    out = {}
    for name, rows in res.items():
        rows.sort()
        diff = [r for r in rows if r[1] != r[2]]
        out[name] = {'differ': [f'{v}: NRPN {n} / SysEx {s}' for v, n, s in diff], 'nrpnRange': [min(r[1] for r in rows), max(r[1] for r in rows)],
                     'sysexRange': [min(r[2] for r in rows), max(r[2] for r in rows)]}
        print(f'{name:12s} NRPN stored {out[name]["nrpnRange"]}, SysEx stored {out[name]["sysexRange"]}, differ at {len(diff)} values '
              f'{out[name]["differ"][:4]}', flush=True)
    json.dump(out, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
