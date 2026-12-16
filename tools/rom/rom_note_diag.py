#!/usr/bin/env python3
"""One note, three views: the firmware (88lib), the model (tools/rom/sc8850_model.py via
make_rom_sf2's curves) and the SoundFont zone generators, for finding where a ROM-built
preset departs from the module.

    local/venv/bin/python tools/rom/rom_note_diag.py 60 84 50
"""
import json
import sys
import tempfile

import numpy as np

import os  # noqa: E402
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_tone_decode as D  # noqa: E402
import sc8850_model as M  # noqa: E402
import make_rom_sf2 as R  # noqa: E402

prog, key, vel = (int(x) for x in sys.argv[1:4])
lsb = int(sys.argv[4]) if len(sys.argv) > 4 else 4
t = next(t for t in json.load(open(D.MAP)) if t['msb'] == 0 and t['lsb'] == lsb and t['program'] == prog)
d = D.rom()
hdr, parts = R.tone_bytes(d, t)
segs, _ = X.run(D.probe(t, [], key=key, vel=vel, hold=1.0, tail=0.3))
seg = segs['n']
by = {}
for x in seg['writes']:
    if x[0] >= seg['on']:
        by.setdefault((x[1], x[3]), {}).setdefault(x[2], []).append(((x[0] - seg['on']) / X.SR, x[4] & ~1))
print(t['name'], 'key', key, 'vel', vel)
for v, r in by.items():
    if 0x1500 not in r:
        continue
    a = r[0x1500]
    f = r.get(0x1300, [])
    print(' firmware voice', v, 'amp', ' '.join(f'{tt:.2f}:{x}' for tt, x in a[::10][:8]))
    print('   cutoff(st re 440)', ' '.join(f'{tt:.2f}:{(x - 0x2dddc) / M.UNITS:+.1f}' for tt, x in f[::10][:8]))
S = R.Samples(tempfile.mkdtemp())
inv = {v: k for k, v in R.G.items()}
for p in parts:
    if not p[0x4f] <= vel <= p[0x51]:
        continue
    amp = M.amp_register(hdr, p, key, 127, env_level=127) * 10 ** (R.velocity_db(p, vel) / 20)
    creg = M.cutoff_register(p, key)
    held, *_ = R.tvf_env(p, key, vel)
    print(' model partial ms', p[2:4].hex(), 'amp peak', round(amp), 'cutoff', ' '.join(f'{x:.2f}:{(creg - 0x2dddc) / M.UNITS + held[int(x * 100)]:+.1f}' for x in (0, .1, .2, .3, .4, .5, .6, .7)))
    for gens, amt, mods in R.partial_zones(hdr, p, S, 0):
        g = dict(gens)
        if (g[43] & 0xff) <= key <= g[43] >> 8 and (g[44] & 0xff) <= vel <= g[44] >> 8:
            print('   sf2 zone', {inv.get(k, k): v for k, v in gens}, 'vel amount', amt, 'mods', [m.hex() for m in mods])
