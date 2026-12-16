#!/usr/bin/env python3
"""Does the output return to digital silence after each insertion-effect type? (#14 / #37 kind of residuals in the EFX)
For each of the 65 EFX types (data ROM name table): the shared stimulus of tools/common/sc8850_stimulus.py (the same messages
and timing as tools/hwtest/sc8850_hwtest_tail.py on the hardware: GS reset, the type, part 1 through the EFX, sends 0, a
chord, release, 50 ms after every message), then TAIL seconds of silence; the emulator's raw output
(24-bit) of the last 10 s: share of nonzero samples, mean (DC) and rms in LSB, and when the output last moved.

    local/venv/bin/python tools/bughunt/sc8850_efx_silence.py ROMDIR OUT.json [--tail 30] [--jobs 8] [--only 0121,...] [--sys0]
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
import sc8850_efx_tables as T  # noqa: E402
import sc8850_stimulus as S  # noqa: E402

SR = 32000


def job(roms, t, tail, sys0=False, seed=0):
    """the shared stimulus (tools/common/sc8850_stimulus.py: the hardware's sysexio timing, 50 ms after every message)"""
    lines = ['wait 32000'] + S.emu_lines(S.efx_tail(efx_type=t, seed=seed, sys0=sys0), 'midip 0') + [f'wait {int(tail * SR)}']
    d = tempfile.mkdtemp()
    raw = os.path.join(d, 'a.raw')
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(d, 't'), raw], input='\n'.join(lines) + '\n', text=True,
                   capture_output=True)
    a = np.round(np.fromfile(raw, np.float32).reshape(-1, 2).astype(np.float64) * 2 ** 23)
    end = a[-10 * SR:]
    nz = np.nonzero(np.any(a != 0, axis=1))[0]
    off = len(a) / SR - tail                       # the release (last note-off + 50 ms), seconds into the raw output
    return dict(nonzero=float((end != 0).mean()), mean=[float(end[:, 0].mean()), float(end[:, 1].mean())],
                rms=float(np.sqrt((end ** 2).mean())), last_move=float(nz[-1] / SR - off) if len(nz) else None,
                tail=tail)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('roms')
    ap.add_argument('out')
    ap.add_argument('--tail', type=float, default=30)
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--only')
    ap.add_argument('--seed', type=int, default=0, help='stimulus variant 0-11 (tools/common/sc8850_stimulus.SEEDS)')
    ap.add_argument('--sys0', action='store_true', help='reverb / chorus / delay levels 0 (40 01 33 / 3A / 58)')
    a = ap.parse_args()
    types = T.rom_types()
    if a.only:
        types = [t for t in types if '%04x' % t[0] in a.only.split(',')]
    with ThreadPoolExecutor(a.jobs) as ex:
        res = list(ex.map(lambda t: (t, job(a.roms, t[0], a.tail, a.sys0, a.seed)), types))
    out = {}
    for (t, name), r in res:
        out['%04x' % t] = dict(name=name, **r)
        flag = 'INVALID' if r['last_move'] is None else 'ok' if r['nonzero'] == 0 else 'RESIDUAL'
        lm = 'no sound at all' if r['last_move'] is None else 'never silent' if r['nonzero'] else \
            f"silent from {r['last_move']:.1f} s"
        print(f"{t:04x} {name:16s} {flag:8s} nonzero {r['nonzero']:.3f} mean {r['mean'][0]:+.1f}/{r['mean'][1]:+.1f} rms {r['rms']:.1f}  {lm}")
    json.dump(out, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
