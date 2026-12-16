#!/usr/bin/env python3
"""Checks the model's TVA time keyfollow (+67/+68, log2 factor = n (key - 64) 0.00155) against the
hardware takes: per tone the level-curve error (tools/sf2/zone_merge.py model vs the take, dB) with the
bytes as decoded and with n negated, at envelope time scale 1.0 and 1.161 (a 86.13 Hz timer).
Grouped by the sign of n, this tells whether positive and negative keyfollow behave as modelled.

    local/venv/bin/python tools/rom/check_time_keyfollow.py <samples root> -o local/time_keyfollow.json
"""
import argparse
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

VARIANTS = [('as is', 1.0), ('as is', 1.161), ('flipped', 1.0), ('flipped', 1.161)]


def err(model, z, vel, rec, s):
    Z.TIME_SCALE = s
    lv, _ = Z.sound(model.at(z['root'], vel))
    r = rec[2:]
    p = Z.smooth_db(lv)[:len(r)]
    r = r[:len(p)]
    w = r > r.max() - 40
    d = (p - r)[w]
    return float(np.sqrt(np.mean((d - np.median(d)) ** 2))) if len(d) > 10 else None


def run_tone(path):
    try:
        tone = json.load(open(path)) | {'_dir': os.path.dirname(path)}
        if tone.get('drum'):
            return None
        rt = next((t for t in json.load(open(D.MAP)) if (t['msb'], t['lsb'], t['program']) ==
                   (tone['msb'], tone['lsb'], tone['program'])), None)
        if rt is None:
            return None
        hdr, parts = tone_bytes(D.rom(), rt)
        kf = sorted({p[0x67] - 0x40 for p in parts})
        flipped = [bytes(p[:0x67]) + bytes([0x80 - p[0x67], 0x80 - p[0x68]]) + bytes(p[0x69:]) for p in parts]
        models = {'as is': Z.Model(hdr, parts), 'flipped': Z.Model(hdr, flipped)}
        takes = Z.Takes(tone)
        layer = max(tone['layers'], key=lambda l: l['velocity'])
        per = {f'{m}@{s}': [] for m, s in VARIANTS}
        for z in layer['zones']:
            t = takes.get(z)
            if t.empty or len(t.level) < 30:
                continue
            rec = Z.smooth_db(t.level)
            if np.ptp(rec[rec > rec.max() - 40]) < 6:
                continue                                # level hardly moves: timing cannot show
            es = []
            for m, s in VARIANTS:
                try:
                    es.append(err(models[m], z, layer['velocity'], rec, s))
                except Z.Unmodelled:
                    es.append(None)
            if any(e is None or e > 50 for e in es):
                continue
            for (m, s), e in zip(VARIANTS, es):
                per[f'{m}@{s}'].append(e)
        if not per['as author@example.invalid']:
            return None
        return {'tone': tone['id'], 'name': tone['name'], 'kf': kf, 'takes': len(per['as author@example.invalid']),
                **{k: round(float(np.median(v)), 3) for k, v in per.items()}}
    except Exception as e:                              # noqa: BLE001
        return {'tone': path, 'error': str(e)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('-j', '--jobs', type=int, default=os.cpu_count())
    a = ap.parse_args()
    paths = sorted(glob.glob(os.path.join(a.root, '**', 'tone.json'), recursive=True))
    with Pool(a.jobs) as pool:
        rows = [r for r in pool.imap_unordered(run_tone, paths, chunksize=2) if r]
    json.dump(rows, open(a.output, 'w'), indent=0)
    ok = [r for r in rows if 'error' not in r]
    print(f'{len(ok)} tones ({len(rows) - len(ok)} errors)')
    for label, sel in (('kf > 0', lambda k: all(x > 0 for x in k)), ('kf < 0', lambda k: all(x < 0 for x in k)),
                       ('kf = 0', lambda k: k == [0]), ('mixed', lambda k: min(k) < 0 < max(k) or (0 in k and len(k) > 1))):
        g = [r for r in ok if sel(r['kf'])]
        if not g:
            continue
        cols = '  '.join(f"{k}: {np.median([r[k] for r in g]):.2f}" for k in (f'{m}@{s}' for m, s in VARIANTS))
        wins = sum(r['author@example.invalid'] < r['as author@example.invalid'] - 0.1 for r in g)
        print(f'{label:7s} {len(g):4d} tones  median dB  {cols}   flipped better in {wins}')


if __name__ == '__main__':
    main()
