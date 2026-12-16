#!/usr/bin/env python3
"""Key zones of one tone from its short-note scan (run by `I2SCapture --sample-tones`
in auto mode; can be rerun by hand).

    local/venv/bin/python tools/sampling/tone_zones.py <tone dir> --velocities 79,127 --repeat-null -80

Reads <tone dir>/scan/kKKK_vVVV.wav and writes <tone dir>/zones.json:
    {"layers": [{"velocity": 79, "zones": [{"lo": 21, "hi": 34, "root": 28}, ...]}, ...]}

A zone boundary is where the next key up stops being the same source sample played
faster: its spectrum on a harmonic-number axis jumps, or (for tones that play back
deterministically) its resampled waveform no longer nulls against the key below.
"""
import argparse
import glob
import json
import os
import re
import sys

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sample_analysis import SEMI_DOWN, SEMI_UP, harmonic_spectrum, load, null_db, segment  # noqa: E402

SR = 32000
SEG = 0.25


def zones_for(scan, velocity, trust_null, max_width):
    keys = sorted(k for (k, v) in scan if v == velocity)
    segs = {k: segment(load(scan[(k, velocity)]), SR, SEG * 1.1) for k in keys}
    silent = {k for k in keys if len(segs[k]) < SR * SEG or np.abs(segs[k]).max() < 1e-5}
    rows = []
    for lo, hi in zip(keys, keys[1:]):
        if hi != lo + 1 or lo in silent or hi in silent:
            rows.append((hi, None, None))
            continue
        a = segs[lo][:int(SR * SEG)]
        down = np.stack([resample_poly(segs[hi][:, c], SEMI_UP, SEMI_DOWN) for c in range(2)], axis=1)
        nd, _ = null_db(a, down, search=64)
        d = harmonic_spectrum(segs[hi], hi, SR) - harmonic_spectrum(segs[lo], lo, SR)
        rows.append((hi, nd, float(np.sqrt(np.nanmean(d * d)))))
    nulls = np.array([r[1] for r in rows if r[1] is not None])
    specs = np.array([r[2] for r in rows if r[2] is not None])
    null_med = float(np.median(nulls)) if len(nulls) else 0.0
    spec_med = float(np.median(specs)) if len(specs) else 0.0
    use_null = trust_null and null_med < -12
    spec_limit = max(3 * spec_med, 4.0)
    starts = []
    for k, nd, sp in rows:
        # up high only a few harmonics fit below Nyquist and the spectrum comparison
        # gets unreliable: there the null decides (or a much larger spectrum jump)
        few_harmonics = 440 * 2 ** ((k - 69) / 12) * 8 > SR / 2
        if nd is None:
            starts.append(k)
        elif few_harmonics:
            if (nd > -6) if use_null else (sp > 2 * spec_limit):
                starts.append(k)
        elif sp > spec_limit or (use_null and nd > -6):
            starts.append(k)
    bounds = [keys[0]] + starts + [keys[-1] + 1]
    # Inside a zone the module still follows the key (filter, envelope times), so a wide
    # zone gets a note every `max_width` keys: same source sample, recorded closer by.
    zones = []
    for zi, (lo, nxt) in enumerate(zip(bounds, bounds[1:])):
        parts = -(-(nxt - lo) // max_width)
        edges = [lo + round(i * (nxt - lo) / parts) for i in range(parts + 1)]
        for a, b in zip(edges, edges[1:]):
            zones.append({'lo': a, 'hi': b - 1, 'root': (a + b - 1) // 2, 'source': zi})
    stats = {'nullMedianDb': round(null_med, 1), 'spectrumMedianDb': round(spec_med, 2),
             'nullUsed': use_null, 'silentKeys': sorted(silent),
             'adjacent': [[k, None if nd is None else round(nd, 1), None if sp is None else round(sp, 2)] for k, nd, sp in rows]}
    return zones, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('tone_dir')
    ap.add_argument('--velocities', required=True)
    ap.add_argument('--repeat-null', type=float, default=0.0)
    ap.add_argument('--max-width', type=int, default=6, help='widest key range one note covers')
    a = ap.parse_args()
    scan = {}
    for f in glob.glob(os.path.join(a.tone_dir, 'scan', 'k*_v*.wav')):
        m = re.search(r'/k(\d+)_v(\d+)\.wav$', f)
        if m:
            scan[(int(m.group(1)), int(m.group(2)))] = f
    layers = []
    for v in [int(x) for x in a.velocities.split(',')]:
        zones, stats = zones_for(scan, v, a.repeat_null < -35, a.max_width)
        layers.append({'velocity': v, 'zones': zones, 'stats': stats})
        print(f'v{v}: {zones[-1]["source"] + 1} source zones, {len(zones)} notes, starts {[z["lo"] for z in zones]} '
              f'(null median {stats["nullMedianDb"]} dB{"" if stats["nullUsed"] else " unused"}, '
              f'spectrum median {stats["spectrumMedianDb"]} dB)')
    json.dump({'layers': layers}, open(os.path.join(a.tone_dir, 'zones.json'), 'w'), indent=1)


if __name__ == '__main__':
    main()
