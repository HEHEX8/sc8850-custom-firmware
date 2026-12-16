#!/usr/bin/env python3
"""EFX type initialisation check (bug hunt): after an EFX type is selected, is every parameter's DSP state what its
stored default value gives? For each type: select it, read the stored parameter values (RAM 0x100064c + n, n = 0-19)
and dump the LSP program; then for each parameter the type documents, send another value and the default back and
dump again. Words that differ from the freshly selected state mean the selection left the DSP with something the
default value does not produce (the firmware skips a resend of an unchanged value, so it stays until the parameter is
changed). Each finding is then rendered (saw note, part 1 through the EFX) both ways and compared in octave bands:
words that only hold internal state (e.g. Humanizer's vowel morph) give the same sound.

    local/venv/bin/python tools/bughunt/sc8850_efx_init_check.py OUT.json [--jobs 9] [--only 0161,...]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_efx_order_check import prog, ranges  # noqa: E402
from sc8850_efx_tables import gs, rom_types  # noqa: E402

PARAMS_RAM = 0x100064c
EDGES = [100, 200, 400, 800, 1600, 3200, 6400, 12800]


def select_lines(t):
    return ['wait 3200', 'midi c0 51', 'midi b0 5b 00', 'midi b0 5d 00', gs(0x400300, [t >> 8, t & 0xff]), gs(0x404122, [1]),
            'wait 12800']


def run(lines, tmp):
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tmp + '.t'], input='\n'.join(lines) + '\n', text=True, capture_output=True)


def bands(t, extra, tmp):
    raw = tmp + '.raw'
    lines = select_lines(t) + extra + ['wait 9600', 'midi 90 30 64', 'wait 48000', 'midi 80 30 00']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tmp + '.t', raw], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    a = np.fromfile(raw, np.float32).reshape(-1, 2).mean(axis=1)[-40000:-4000]
    os.remove(raw)
    f = np.fft.rfftfreq(len(a), 1 / 32000)
    P = np.abs(np.fft.rfft(a * np.hanning(len(a)))) ** 2
    return np.array([10 * np.log10(P[(f >= lo) & (f < hi)].sum() + 1e-20) for lo, hi in zip(EDGES, EDGES[1:])])


def check(t, name, tmpd):
    tmp = os.path.join(tmpd, f'{t:04x}')
    run(select_lines(t) + [f'dumplsp {tmp}_0', f'dumpram {tmp}_ram'], tmp)
    base = prog(f'{tmp}_0')
    ram = open(f'{tmp}_ram', 'rb').read()
    dflt = [ram[PARAMS_RAM - 0x1000000 + n] for n in range(20)]
    r = ranges(t)
    lines = select_lines(t)
    tried = []
    for n in range(20):
        if r[n] is None:
            continue
        lo, hi = r[n]
        other = hi if dflt[n] != hi else lo
        if other == dflt[n]:
            continue
        lines += [gs(0x400303 + n, [other]), 'wait 1600', gs(0x400303 + n, [dflt[n]]), 'wait 6400', f'dumplsp {tmp}_{n}']
        tried.append((n, other))
    run(lines, tmp)
    found = []
    prev = base
    floor = None
    for n, other in tried:
        cur = prog(f'{tmp}_{n}')
        d = [i for i in range(len(cur)) if cur[i] != prev[i]]
        if d:
            if floor is None:       # the same setting rendered with a shifted start: LFO phase etc.
                floor = float(np.abs(bands(t, ['wait 1601'], tmp) - bands(t, [], tmp)).max())
            diff = bands(t, [gs(0x400303 + n, [other]), 'wait 1600', gs(0x400303 + n, [dflt[n]]), 'wait 1600'], tmp) - bands(t, [], tmp)
            found.append({'param': n, 'default': dflt[n], 'via': other, 'slots': [f'{i:03x}: {prev[i]:06x}/{cur[i]:06x}' for i in d[:8]],
                          'bandDiffDb': [round(float(x), 2) for x in diff], 'maxDb': round(float(np.abs(diff).max()), 2), 'floorDb': round(floor, 2)})
        prev = cur
    for f in found:
        f['audible'] = f['maxDb'] > max(0.5, 2 * f['floorDb'])
    return t, name, dflt, found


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
        for t, name, dflt, found in ex.map(lambda x: check(x[0], x[1], tmpd), types):
            out[f'{t:04x}'] = {'name': name, 'defaults': dflt, 'notInitialised': found}
            for f in found:
                if not f['audible']:
                    continue
                print(f'{t:04x} {name}: param {f["param"]} (default {f["default"]}, via {f["via"]}) {len(f["slots"])} words, '
                      f'sound max {f["maxDb"]} dB (floor {f["floorDb"]}) {f["bandDiffDb"]}', flush=True)
    json.dump(out, open(a.out, 'w'), indent=1)
    print(f'{len(types)} types, {sum(len(v["notInitialised"]) for v in out.values())} word findings, '
          f'{sum(1 for v in out.values() for f in v["notInitialised"] if f["audible"])} above the noise floor')


if __name__ == '__main__':
    main()
