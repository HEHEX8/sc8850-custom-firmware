#!/usr/bin/env python3
"""How much slower the module runs the firmware's envelopes than the ROM model (its time tables
were measured on the emulator, whose voice-control timer is assumed to be 100 Hz): for every
hardware take whose level moves while held, the envelope time factor s that makes the model's
level curve (tools/sf2/zone_merge.py: TVA envelope x ROM sample energy x TVF) best match the take.
A timer at 44100/512 = 86.13 Hz would give s = 1.161 everywhere.

    local/venv/bin/python tools/rom/fit_time_scale.py <samples root> -o local/time_scale.json [--only ...]
"""
import argparse
import fnmatch
import glob
import json
import os
import sys
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_tone_decode as D  # noqa: E402
import zone_merge as Z  # noqa: E402
from make_rom_sf2 import tone_bytes  # noqa: E402

SCALES = np.round(np.arange(0.80, 1.60, 0.01), 3)


def fit_take(m, takes, z, vel):
    """(best s, error at best, error at s=1, level range dB) for one take, or None."""
    t = takes.get(z)
    if t.empty or len(t.level) < 30:
        return None
    rec = Z.smooth_db(t.level)
    n = min(len(rec), len(Z.TIMES) + 2)
    best = None
    errs = []
    for s in SCALES:
        Z.TIME_SCALE = s
        try:
            lv, _ = Z.sound(m.at(int(np.clip(z['root'], 0, 127)), vel))
        except Z.Unmodelled:
            return None
        # take frames start at the onset (frame 0 = 0 s); the model's TIMES start at 0.04 s
        r = rec[2:n]
        p = Z.smooth_db(lv)[:len(r)]
        r = r[:len(p)]
        w = r > r.max() - 40
        d = (p - r)[w]
        e = float(np.sqrt(np.mean((d - np.median(d)) ** 2))) if len(d) > 10 else np.inf
        errs.append(e)
        if best is None or e < best[1]:
            best = (float(s), e)
    Z.TIME_SCALE = 100 / 86.13
    rng = float(np.ptp(rec[2:n][rec[2:n] > rec.max() - 40])) if n > 12 else 0.0
    e1 = errs[int(np.argmin(np.abs(SCALES - 1.0)))]
    return best[0], best[1], e1, rng


def run_tone(path):
    tone = json.load(open(path)) | {'_dir': os.path.dirname(path)}
    if tone.get('drum'):
        return []
    rt = next((t for t in json.load(open(D.MAP)) if (t['msb'], t['lsb'], t['program']) ==
               (tone['msb'], tone['lsb'], tone['program'])), None)
    if rt is None:
        return []
    hdr, parts = tone_bytes(D.rom(), rt)
    m = Z.Model(hdr, parts)
    takes = Z.Takes(tone)
    out = []
    layer = max(tone['layers'], key=lambda l: l['velocity'])
    for z in layer['zones']:
        try:
            r = fit_take(m, takes, z, layer['velocity'])
        except Exception:                                   # noqa: BLE001 - skip odd takes
            r = None
        if r:
            out.append({'tone': tone['id'], 'name': tone['name'], 'key': z['root'], 'velocity': layer['velocity'],
                        'scale': r[0], 'err': round(r[1], 3), 'err_at_1': round(r[2], 3), 'range_db': round(r[3], 1)})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('--only', action='append')
    ap.add_argument('-j', '--jobs', type=int, default=os.cpu_count())
    a = ap.parse_args()
    paths = sorted(glob.glob(os.path.join(a.root, '**', 'tone.json'), recursive=True))
    if a.only:
        paths = [p for p in paths if any(fnmatch.fnmatch(json.load(open(p))['id'], x) for x in a.only)]
    rows = []
    with Pool(a.jobs) as pool:
        for r in pool.imap_unordered(run_tone, paths):
            rows += r
    json.dump(rows, open(a.output, 'w'), indent=0)
    # takes whose level really moves while held (the envelope's time matters) and that fit well
    s = np.array([r['scale'] for r in rows if r['range_db'] >= 10 and r['err'] < 1.5])
    print(f'{len(rows)} takes, {len(s)} with >= 10 dB of movement and a good fit')
    if len(s):
        print(f'scale median {np.median(s):.3f}, IQR {np.percentile(s, 25):.3f}-{np.percentile(s, 75):.3f} '
              f'(86.13 Hz timer: 1.161)')
        hist, edges = np.histogram(s, bins=np.arange(0.80, 1.61, 0.04))
        for h, e in zip(hist, edges):
            print(f'  {e:.2f} {"#" * int(round(60 * h / max(hist.max(), 1)))} {h}')


if __name__ == '__main__':
    main()
