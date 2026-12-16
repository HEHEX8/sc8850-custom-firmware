#!/usr/bin/env python3
"""Recording plan from the ROM and the emulator surveys: which notes to record for every tone
and drum kit key, instead of finding that out on the module (`--sample-tones` "planned" mode).

    local/venv/bin/python tools/sampling/make_plan.py --rom-tones local/rom/8850map.json \
        --tone-survey local/sampling_plans/velocity_8850.json --drum-groups local/sampling_plans/drum_groups_8850.json \
        --drum-survey local/sampling_plans/velocity_drums_8850.json -o local/samples/plan_8850.json

Per tone:
- zones: the union of its partials' multisample zones (ROM), zones wider than --max-width keys
  split (the module still follows the key inside a zone), recorded between keys 21 and 108
- velocity layers: every change of the sounding partials (ROM) splits; inside those, the
  timbre's change with velocity (emulator, 1/3-octave shapes) is either left to a
  velocity-to-filter modulator, when a static low-pass reproduces it within --filter-fit dB,
  or recorded as further layers wherever it drifts more than --layer-shape dB
- each layer is recorded at its loudest velocity; the level at the others comes from the
  measured velocity curve (the SoundFont's modulator is fitted to it)
Drum kits: every key sounding like an earlier kit's key (bit-identical on the emulator) refers to
it; the others get layers like a tone.
"""
import argparse
import json

import numpy as np

VELS = [127, 112, 96, 80, 64, 48, 32, 16]
F = np.array([63 * 2 ** (b / 3) for b in range(24)])
FCS = np.geomspace(100, 20000, 120)
QS = (0.707, 1.0, 1.4, 2.0)
LP = {(fc, q): -10 * np.log10((1 - (F / fc) ** 2) ** 2 + (F / (fc * q)) ** 2) for fc in FCS for q in QS}


def shape_err(ref, tgt, h=0.0):
    ok = (ref > ref.max() - 50) | (tgt > tgt.max() - 50)
    d = (tgt - ref - h)[ok]
    return float(np.sqrt(((d - d.mean()) ** 2).mean()))


def best_lowpass(ref, tgt):
    best = (shape_err(ref, tgt), None, None)
    for (fc, q), h in LP.items():
        e = shape_err(ref, tgt, h)
        if e < best[0]:
            best = (e, fc, q)
    return best


def curve(x, kind):
    """SoundFont modulator curves on 0..1 (concave/convex as in the spec)."""
    x = np.clip(x, 0, 1)
    if kind == 'linear':
        return x
    if kind == 'concave':
        return np.where(x < 1, np.clip(-(40 / 96) * np.log10(np.maximum(1 - x, 1e-9)), 0, 1), 1.0)
    return 1 - curve(1 - x, 'concave')


def lowpass(fc, q):
    return -10 * np.log10((1 - (F / fc) ** 2) ** 2 + (F / (fc * q)) ** 2)


def fit_filter(B, top, inside):
    """The velocity-to-cutoff modulator that best turns the top velocity's spectrum into the
    others': cutoff = 13500 cents + amount * curve((top - v) / top), within what a SoundFont can
    hold (amount -12000..0 cents, the three curves, a few Q). Judged on the spectra themselves.
    Returns (amount, curve, q, worst shape error dB)."""
    best = None
    for kind in ('linear', 'concave', 'convex'):
        for q in QS:
            for amount in range(-12000, 1, 150):
                worst = 0.0
                for v in inside[1:]:
                    cents = 13500 + amount * float(curve((top - v) / top, kind))
                    fc = 8.176 * 2 ** (cents / 1200)
                    h = lowpass(fc, q) if fc < 16000 else 0.0
                    worst = max(worst, shape_err(B[top], B[v], h))
                if best is None or worst < best[3]:
                    best = (amount, kind, q, round(worst, 2))
    return best


def plan_layers(splits, bands, fit_db, shape_db):
    """Velocity layers [lo, hi] (hi recorded) and, when a filter covers a layer, its model."""
    bounds = sorted(set([1] + [s for s in splits if 1 < s <= 127] + [128]))
    rom_layers = [(lo, nx - 1) for lo, nx in zip(bounds, bounds[1:])]
    B = {int(v): np.array(b) for v, b in (bands or {}).items()}
    layers = []
    for lo, hi in reversed(rom_layers):
        inside = [v for v in VELS if lo <= v <= hi and v in B]
        if len(inside) < 2:
            layers.append({'lo': lo, 'hi': hi})
            continue
        top = inside[0]
        fits = [best_lowpass(B[top], B[v]) for v in inside[1:]]
        moved = [shape_err(B[top], B[v]) for v in inside[1:]]
        if max(moved) < 1.0:
            layers.append({'lo': lo, 'hi': hi})
            continue
        if max(f[0] for f in fits) < fit_db:
            amount, kind, q, worst = fit_filter(B, top, inside)
            if worst < fit_db:
                layers.append({'lo': lo, 'hi': hi, 'filter': {'amount': amount, 'curve': kind, 'q': q,
                                                              'errDb': worst, 'fromVelocity': top}})
                continue
        # record more layers where the timbre drifts past shape_db from the current layer's top
        cur_hi, ref = hi, top
        for i, v in enumerate(inside[1:], 1):
            if shape_err(B[ref], B[v]) > shape_db:
                cut = (inside[i - 1] + v) // 2 + 1          # between the two survey points
                layers.append({'lo': cut, 'hi': cur_hi})
                cur_hi, ref = cut - 1, v
        layers.append({'lo': lo, 'hi': cur_hi})
    layers.sort(key=lambda l: l['lo'])
    for l in layers:
        l['velocity'] = l['hi']
    return layers


def plan_zones(starts, width, lo_key=21, hi_key=108):
    bounds = [0] + [s for s in starts if 0 < s < 128] + [128]
    zones = []
    for src, (lo, nx) in enumerate(zip(bounds, bounds[1:])):
        a, b = max(lo, lo_key), min(nx - 1, hi_key)
        if b < a:
            continue
        parts = -(-(b - a + 1) // width)
        edges = [a + round(i * (b - a + 1) / parts) for i in range(parts + 1)]
        for x, y in zip(edges, edges[1:]):
            zones.append({'lo': x, 'hi': y - 1, 'root': (x + y - 1) // 2, 'source': src})
    return zones


def sweep(row):
    lv = (row or {}).get('levelDb') or {}
    return [[127, 0.0]] + [[int(v), d] for v, d in lv.items()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--rom-tones', required=True)
    ap.add_argument('--tone-survey', required=True)
    ap.add_argument('--drum-groups')
    ap.add_argument('--drum-survey')
    ap.add_argument('--map', default='8850Map')
    ap.add_argument('--max-width', type=int, default=6)
    ap.add_argument('--filter-fit', type=float, default=2.0, help='largest shape error a filter model may leave (dB)')
    ap.add_argument('--layer-shape', type=float, default=3.0, help='timbre drift that starts a recorded layer (dB)')
    ap.add_argument('--hold', type=float, default=4.0)
    ap.add_argument('--release', type=float, default=4.0)
    ap.add_argument('-o', '--output', required=True)
    a = ap.parse_args()

    survey = {(r['program'], r['msb']): r for r in json.load(open(a.tone_survey))}
    tones, notes = [], 0
    for t in json.load(open(a.rom_tones)):
        s = survey.get((t['program'], t['msb']), {})
        layers = plan_layers(t['velocitySplits'], s.get('bands'), a.filter_fit, a.layer_shape)
        zones = plan_zones(t['zoneStarts'], a.max_width)
        notes += len(layers) * len(zones)
        tones.append({'id': f"{a.map}/{t['msb']:03d}-{t['lsb']:03d}-{t['program'] + 1:03d}", 'name': t['name'],
                      'msb': t['msb'], 'lsb': t['lsb'], 'program': t['program'], 'drum': False, 'mode': 'planned',
                      'keys': [], 'velocities': [], 'hold': a.hold, 'release': a.release,
                      'layers': layers, 'zones': zones,
                      'velocity': {'sweep': sweep(s), 'starts': [l['lo'] for l in layers[1:]]},
                      'rom': {'partials': [p['msName'] for p in t['partials']]}})
    print(f'{len(tones)} tones: {notes} notes, {sum(1 for t in tones for l in t["layers"] if "filter" in l)} layers modelled by a filter')

    if a.drum_groups:
        dsurvey = {(r['kit'], r['key']): r for r in json.load(open(a.drum_survey))} if a.drum_survey else {}
        dnotes = 0
        for kit in json.load(open(a.drum_groups)):
            tid = f"{a.map}/drum-{kit['msb']:03d}-{kit['lsb']:03d}-{kit['program'] + 1:03d}"
            keys = []
            for k in kit['keys']:
                if k['sameAs']:
                    src = k['sameAs']
                    keys.append({'key': k['key'], 'sameAs': f"{a.map}/drum-{kit['msb']:03d}-{kit['lsb']:03d}-{src['program'] + 1:03d}#{src['key']}"})
                    continue
                s = dsurvey.get((kit['name'], k['key']), {})
                layers = plan_layers([], s.get('bands'), a.filter_fit, a.layer_shape)
                dnotes += len(layers)
                keys.append({'key': k['key'], 'layers': layers, 'velocity': {'sweep': sweep(s), 'starts': [l['lo'] for l in layers[1:]]}})
            tones.append({'id': tid, 'name': kit['name'], 'msb': kit['msb'], 'lsb': kit['lsb'], 'program': kit['program'],
                          'drum': True, 'mode': 'planned', 'keys': [k['key'] for k in keys], 'velocities': [],
                          'hold': 0.3, 'release': 8.0, 'drumKeys': keys})
        print(f'drum kits: {dnotes} notes')
    json.dump({'format': 2, 'map': a.map, 'tones': tones}, open(a.output, 'w'), indent=1)


if __name__ == '__main__':
    main()
