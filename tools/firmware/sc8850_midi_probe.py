#!/usr/bin/env python3
"""Probes which MIDI messages the SC-8850 firmware acts on, on the 88EmuCli emulation
(tools/firmware/emu_probe.py): every control change, every RPN and NRPN number, drum-key NRPNs, Roland
model IDs, universal SysEx candidates and the SysEx addresses found in the program ROM but not
in the manual. Writes the tests that changed the sound, with what changed.

    local/venv/bin/python tools/firmware/sc8850_midi_probe.py -o local/definitions/probe_results.json [--only cc,nrpn]
"""
import argparse
import json
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import emu_probe as P  # noqa: E402

MEL = dict(ch=0, key=60, vel=100)
DRUM = dict(ch=9, key=38, vel=100)


def setup(ch):
    return P.base_setup(ch)


def significant(r):
    if r is None:
        return False
    if 'silent' in r:
        return r['silent'] != r['baseSilent']
    return (abs(r['level']) > 0.3 or abs(r['balance']) > 0.3 or abs(r['centroid'] - 1) > 0.02 or
            abs(r['cents']) > 5 or abs(r['envelope']) > 0.5)


def cc_tests():
    t = []
    for cc in range(0, 120):
        for v in (0, 127):
            t.append(({'kind': 'cc', 'cc': cc, 'value': v}, MEL | {'setup': setup(0), 'pre': [bytes([0xB0, cc, v])]}))
    return t


def param_tests(kind, msb_range, lsb_range, value, base, key=None):
    sel = (101, 100) if kind == 'rpn' else (99, 98)
    t = []
    for msb in msb_range:
        for lsb in lsb_range:
            ch = base['ch']
            pre = [bytes([0xB0 | ch, sel[0], msb]), bytes([0xB0 | ch, sel[1], lsb]), bytes([0xB0 | ch, 6, value]),
                   bytes([0xB0 | ch, 38, 0])]
            t.append(({'kind': kind, 'msb': msb, 'lsb': lsb, 'value': value, 'part': 'drum' if ch == 9 else 'melodic'},
                      base | {'setup': setup(ch), 'pre': pre}))
    return t


def model_tests():
    # master volume to a low value through each model ID (address 40 00 04, GS layout)
    t = []
    for m in range(0x00, 0x80):
        t.append(({'kind': 'model', 'model': m}, MEL | {'setup': setup(0), 'pre': [P.roland(m, [0x40, 0, 4], [0x20])]}))
    return t


def address_tests():
    t = []
    for addr, vals in (([0x0C, 0x10, 0x00], [[0x00, 0x04, 0x00, 0x00], [0x00, 0x0C, 0x00, 0x00], [0x00, 0x08, 0x00, 0x00]]),
                       ([0x40, 0x41, 0x19], [[0x00], [0x7F], [0x40], [0x01]]),
                       ([0x40, 0x10, 0x18], [[0x00], [0x7F]])):
        for v in vals:
            t.append(({'kind': 'address', 'address': ''.join('%02X' % b for b in addr), 'data': ''.join('%02X' % b for b in v)},
                      MEL | {'setup': setup(0), 'pre': [P.roland(0x42, addr, v)]}))
    for off in range(0x30, 0x38):
        for v in (0x00, 0x7F):
            t.append(({'kind': 'address', 'address': '4041%02X' % off, 'data': '%02X' % v},
                      MEL | {'setup': setup(0), 'pre': [P.roland(0x42, [0x40, 0x41, off], [v])]}))
    return t


def universal_tests():
    cands = [('master balance', [0xF0, 0x7F, 0x7F, 0x04, 0x02, 0x00, 0x00, 0xF7]),
             ('master balance R', [0xF0, 0x7F, 0x7F, 0x04, 0x02, 0x7F, 0x7F, 0xF7]),
             ('master volume', [0xF0, 0x7F, 0x7F, 0x04, 0x01, 0x00, 0x20, 0xF7]),
             ('master fine tune', [0xF0, 0x7F, 0x7F, 0x04, 0x03, 0x00, 0x60, 0xF7]),
             ('master coarse tune', [0xF0, 0x7F, 0x7F, 0x04, 0x04, 0x00, 0x4C, 0xF7]),
             ('GM1 on', [0xF0, 0x7E, 0x7F, 0x09, 0x01, 0xF7]),
             ('GM off', [0xF0, 0x7E, 0x7F, 0x09, 0x02, 0xF7]),
             ('GM2 on', [0xF0, 0x7E, 0x7F, 0x09, 0x03, 0xF7]),
             ('channel pressure dest pitch', [0xF0, 0x7F, 0x7F, 0x09, 0x01, 0x00, 0x00, 0x4C, 0xF7]),
             ('poly pressure dest pitch', [0xF0, 0x7F, 0x7F, 0x09, 0x02, 0x00, 0x00, 0x4C, 0xF7]),
             ('CC dest pitch cc16', [0xF0, 0x7F, 0x7F, 0x09, 0x03, 0x00, 0x10, 0x00, 0x4C, 0xF7]),
             ('key-based level', [0xF0, 0x7F, 0x7F, 0x0A, 0x01, 0x00, 60, 0x07, 0x10, 0xF7]),
             ('key-based pan', [0xF0, 0x7F, 0x7F, 0x0A, 0x01, 0x00, 60, 0x0A, 0x00, 0xF7]),
             ('scale tune', [0xF0, 0x7E, 0x7F, 0x08, 0x08, 0x03, 0x7F, 0x7F] + [0x10] * 12 + [0xF7]),
             ('MTS single note (realtime)', [0xF0, 0x7F, 0x7F, 0x08, 0x02, 0x00, 0x01, 60, 62, 0, 0, 0xF7]),
             ('MTS octave 2-byte', [0xF0, 0x7E, 0x7F, 0x08, 0x09, 0x03, 0x7F, 0x7F] + [0x20, 0x00] * 12 + [0xF7])]
    t = []
    for name, m in cands:
        test = MEL | {'setup': setup(0), 'pre': [bytes(m)]}
        if name.startswith(('channel pressure', 'poly pressure', 'CC dest')):
            follow = {'channel pressure': bytes([0xD0, 0x7F]), 'poly pressure': bytes([0xA0, 60, 0x7F]),
                      'CC dest': bytes([0xB0, 0x10, 0x7F])}
            test['during'] = [(0.1, v) for k, v in follow.items() if name.startswith(k)]
        t.append(({'kind': 'universal', 'name': name}, test))
    return t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('--only')
    ap.add_argument('--jobs', type=int, default=8)
    a = ap.parse_args()
    groups = {
        'cc': cc_tests,
        'nrpn': lambda: param_tests('nrpn', range(128), range(128), 0x00, MEL),
        'rpn': lambda: param_tests('rpn', range(128), range(128), 0x7F, MEL),
        'drumnrpn': lambda: param_tests('nrpn', range(128), [38], 0x00, DRUM),
        'model': model_tests,
        'address': address_tests,
        'universal': universal_tests,
    }
    want = a.only.split(',') if a.only else list(groups)
    results = []
    for g in want:
        tests = groups[g]()
        res = P.run([t for _, t in tests], jobs=a.jobs, batch=64)
        hits = [dict(info, effect=r) for (info, _), r in zip(tests, res) if significant(r)]
        print(f'{g}: {len(tests)} tests, {len(hits)} acted on', flush=True)
        results += [dict(info, effect=r) for (info, _), r in zip(tests, res) if significant(r) or info['kind'] in ('address', 'universal', 'model')]
    json.dump(results, open(a.output, 'w'), indent=1, default=float)


if __name__ == '__main__':
    main()
