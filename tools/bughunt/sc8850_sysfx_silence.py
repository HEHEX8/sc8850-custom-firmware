#!/usr/bin/env python3
"""Does each system effect on its own return to digital silence? (#37 kind of residuals in the reverb / chorus / delay)
No insertion effect: GS reset, one effect's macro and parameters, part 1 sent only to it (CC 91 / 93 / 94 = 127, the
others 0, its sends to the other effects 0), a loud piano chord for 1.5 s, then TAIL seconds of silence; the
emulator's raw 24-bit output of the last 10 s (share of nonzero samples, mean, rms) and when it last moved.

    local/venv/bin/python tools/bughunt/sc8850_sysfx_silence.py ROMDIR OUT.json [--tail 30] [--jobs 9] [--only cho,dly,rev]

GS addresses (40 01 xx): reverb 31 character, 34 time; chorus 38 macro, 3B feedback, 3F / 40 sends to reverb / delay;
delay 50 macro, 59 feedback, 5A send to reverb.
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

SR = 32000


def configs(only):
    out = []
    if 'rev' in only:
        out += [(f'rev char {c} time {t}', 0x5b, [(0x400131, c), (0x400134, t)]) for c in range(8) for t in (64, 127)]
    if 'cho' in only:
        out += [(f'cho macro {m} fb {"max" if fb else "def"}', 0x5d, [(0x400138, m), (0x40013f, 0), (0x400140, 0)] +
                 ([(0x40013b, 127)] if fb else [])) for m in range(8) for fb in (0, 1)]
    if 'dly' in only:
        out += [(f'dly macro {m} fb {"max" if fb else "def"}', 0x5e, [(0x400150, m), (0x40015a, 0)] +
                 ([(0x400159, 127)] if fb else [])) for m in range(10) for fb in (0, 1)]
    return out


def job(roms, cfg, tail):
    name, cc, params = cfg
    lines = ['wait 32000', T.gs(0x40007f, [0]), 'wait 16000'] + [T.gs(a, [v]) for a, v in params] + ['wait 6400']
    lines += ['midi b0 5b 00', 'midi b0 5d 00', 'midi b0 5e 00', f'midi b0 {cc:02x} 7f', 'midi b0 07 7f', 'midi c0 00', 'wait 3200']
    lines += [f'midi 90 {n:02x} 7f' for n in (48, 55, 60, 64, 67, 72)] + ['wait 48000']
    lines += [f'midi 80 {n:02x} 00' for n in (48, 55, 60, 64, 67, 72)] + [f'wait {int(tail * SR)}']
    d = tempfile.mkdtemp()
    raw = os.path.join(d, 'a.raw')
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(d, 't'), raw], input='\n'.join(lines) + '\n', text=True,
                   capture_output=True)
    a = np.round(np.fromfile(raw, np.float32).reshape(-1, 2).astype(np.float64) * 2 ** 23)
    end = a[-10 * SR:]
    nz = np.nonzero(np.any(a != 0, axis=1))[0]
    off = len(a) / SR - tail
    return dict(nonzero=float((end != 0).mean()), mean=[float(end[:, 0].mean()), float(end[:, 1].mean())],
                rms=float(np.sqrt((end ** 2).mean())), last_move=float(nz[-1] / SR - off) if len(nz) else None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('roms')
    ap.add_argument('out')
    ap.add_argument('--tail', type=float, default=30)
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--only', default='rev,cho,dly')
    ap.add_argument('--fbmax', action='store_true', help='only the maximum-feedback chorus / delay settings (use a long --tail)')
    a = ap.parse_args()
    cfgs = configs(a.only.split(','))
    if a.fbmax:
        cfgs = [c for c in cfgs if 'fb max' in c[0]]
    with ThreadPoolExecutor(a.jobs) as ex:
        res = list(ex.map(lambda c: (c[0], job(a.roms, c, a.tail)), cfgs))
    out = {}
    for name, r in res:
        out[name] = r
        lm = 'never silent' if r['nonzero'] else f"silent from {r['last_move']:.1f} s"
        print(f"{name:22s} {'ok' if r['nonzero'] == 0 else 'RESIDUAL':8s} nonzero {r['nonzero']:.3f} "
              f"mean {r['mean'][0]:+.1f}/{r['mean'][1]:+.1f} rms {r['rms']:.1f}  {lm}")
    json.dump(out, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
