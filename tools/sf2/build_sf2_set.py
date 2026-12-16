#!/usr/bin/env python3
"""Builds a whole sampled bank as a set of SoundFonts: one SoundFont may index at most 65535
generators and zones, so a full map (1300 tones, ~66000 notes) takes about twenty files.

    local/venv/bin/python tools/sf2/build_sf2_set.py <samples root> -o <out prefix> [--name SC-8850]
        [--merge merge.json] [--rate 48000] [-j 4]

- tones are ordered as the module numbers them (melodic by program, then bank; drum kits last) and
  cut into groups whose estimated generator count stays under --limit
- one gain for every file (--gain-db of tools/sf2/make_sf2.py), from the loudest take after the velocity
  compensation, so levels between files keep the module's relation
- each group is built by tools/sf2/make_sf2.py; a group that still overflows is split in two and rebuilt
- writes <prefix>_NN.sf2 plus <prefix>_files.json (which tones went where)
"""
import argparse
import glob
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import make_sf2 as S  # noqa: E402

GENS_PER_CHANNEL_ZONE = 12       # add_zones: ranges, pan, release, modes, env, filter, root, sample (+ bag)


def load_tones(root, merge):
    tones = [json.load(open(p)) | {'_dir': os.path.dirname(p)}
             for p in sorted(glob.glob(os.path.join(root, '**', 'tone.json'), recursive=True))]
    if merge:
        m = json.load(open(merge))['tones']
        for t in tones:
            if t['id'] in m:
                t['layers'] = m[t['id']]['layers']
                if m[t['id']].get('velocity'):
                    t['velocity'] = m[t['id']]['velocity']
    return tones


def drum_keys_resolved(t, by_id):
    """A kit's keys with their notes, following sameAs to the kit that recorded them."""
    out = []
    for k in t.get('keys', []):
        seen = set()
        while 'sameAs' in k and 'notes' not in k and k['sameAs'] not in seen:
            seen.add(k['sameAs'])
            sid, skey = k['sameAs'].rsplit('#', 1)
            src = by_id.get(sid)
            ks = [x for x in (src or {}).get('keys', []) if x['key'] == int(skey)]
            if not ks:
                break
            k = ks[0] | {'key': k['key']}
        if 'notes' in k:
            out.append(k)
    return out


def estimate(t, by_id):
    """(generators, [each take's peak after velocity compensation, linear]) for one tone."""
    notes = []
    if t['drum']:
        for k in drum_keys_resolved(t, by_id):
            amount = S.key_amount(k)
            notes += [(n['peakDb'], n['velocity'], amount) for n in k['notes']]
    else:
        amount = S.velocity_amount(t)
        for l in t['layers']:
            notes += [(z['peakDb'], l['velocity'], amount) for z in l['zones']]
    gens = sum(2 * (GENS_PER_CHANNEL_ZONE + 1) for _ in notes) + 8
    loud = [10 ** (p / 20) * 10 ** (a / 960 * 40 * np.log10(127 / v) / 20) for p, v, a in notes]
    return gens, loud


def build_group(args):
    root, out, name, ids, gain_db, rate, merge = args
    try:
        S.build(root, out, name, rate, ids, gain_db, merge)
        return out, ids, None
    except SystemExit as e:
        return out, ids, str(e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('-o', '--output', required=True, help='output prefix: <prefix>_NN.sf2')
    ap.add_argument('--name', default='SC-8850')
    ap.add_argument('--merge')
    ap.add_argument('--rate', type=int)
    ap.add_argument('--limit', type=int, default=55000, help='estimated generators per file')
    ap.add_argument('--headroom-db', type=float, default=1.0, help='below -0.5 dBFS for the 99.9th percentile take')
    ap.add_argument('-j', '--jobs', type=int, default=4)
    a = ap.parse_args()
    tones = load_tones(a.root, a.merge)
    by_id = {t['id']: t for t in tones}
    est = {t['id']: estimate(t, by_id) for t in tones}
    # the 99.9th percentile of all takes sets the level (make_sf2 limits the few above it), so one
    # outlier (a tiny velocity layer raised by 40 dB or more) does not make every file quiet
    peaks = np.concatenate([np.array(l) for _, l in est.values() if l])
    loudest = float(np.percentile(peaks, 99.9))
    gain_db = round(-0.5 - a.headroom_db - 20 * np.log10(loudest), 2)
    print(f'{len(tones)} tones; one gain for all files: {gain_db:+.2f} dB')
    order = sorted(tones, key=lambda t: (t['drum'], t['program'], t['msb'], t['lsb']))
    groups, cur, gens = [], [], 0
    for t in order:
        g = est[t['id']][0]
        if cur and (gens + g > a.limit or cur[-1]['drum'] != t['drum']):
            groups.append(cur)
            cur, gens = [], 0
        cur.append(t)
        gens += g
    if cur:
        groups.append(cur)
    jobs = [(a.root, f'{a.output}_{i + 1:02d}.sf2', f'{a.name} {i + 1}', [t['id'] for t in g], gain_db, a.rate, a.merge)
            for i, g in enumerate(groups)]
    print(f'{len(jobs)} files')
    done, pending = [], jobs
    while pending:
        retry = []
        with ProcessPoolExecutor(a.jobs) as ex:
            for out, ids, err in ex.map(build_group, pending):
                if err is None:
                    done.append((out, ids))
                    print(f'{out}: {len(ids)} tones, {os.path.getsize(out) / 1e6:.0f} MB', flush=True)
                elif 'over the 65535' in err and len(ids) > 1:
                    h = len(ids) // 2
                    base = out[:-4]
                    print(f'{out}: {err.splitlines()[0]} -> split in two', flush=True)
                    retry += [(a.root, base + 'a.sf2', a.name + ' a', ids[:h], gain_db, a.rate, a.merge),
                              (a.root, base + 'b.sf2', a.name + ' b', ids[h:], gain_db, a.rate, a.merge)]
                else:
                    print(f'{out}: FAILED {err}', flush=True)
        pending = retry
    json.dump({'gain_db': gain_db, 'files': [{'file': os.path.basename(o), 'tones': ids} for o, ids in sorted(done)]},
              open(a.output + '_files.json', 'w'), indent=1)


if __name__ == '__main__':
    main()
