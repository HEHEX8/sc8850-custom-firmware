#!/usr/bin/env python3
"""How far a tone's sampling can be thinned: null tests on the notes recorded by
`I2SCapture --sample-tones`.

    local/venv/bin/python tools/sampling/sample_analysis.py local/samples/8850Map/000-004-001 [--json out.json]

- velocity: each velocity against the loudest at the same key, after the best
  gain. A deep null means the module only scales the level (one layer is enough).
- keys: each key against the key below, the upper one resampled down a semitone.
  Inside one of the module's multisample zones the null is deep; at a zone
  boundary (another source sample) it collapses. Those boundaries are the only
  keys that must be sampled.
"""
import argparse
import glob
import json
import os
import re
import struct
import sys

import numpy as np
from scipy.signal import resample_poly

SEG = 0.5          # seconds compared, from the onset
SEMI_UP, SEMI_DOWN = 1782, 1682   # 2^(1/12) to 1e-5


def load(path):
    d = open(path, 'rb').read()
    i = d.find(b'data')
    n = struct.unpack('<I', d[i + 4:i + 8])[0]
    b = np.frombuffer(d[i + 8:i + 8 + n], dtype=np.uint8).reshape(-1, 3).astype(np.int32)
    v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
    v = np.where(v >= 1 << 23, v - (1 << 24), v).reshape(-1, 2).astype(np.float64)
    v -= np.median(v[:1000], axis=0)            # the module's DC offset (idle pre-roll)
    return v / (1 << 23)


def onset(x):
    a = np.abs(x).max(axis=1)
    return int(np.argmax(a > a.max() * 1e-2))


def segment(x, sr, seconds=SEG):
    o = onset(x)
    return x[o:o + int(sr * seconds)]


def null_db(a, b, search=64):
    """Residual of b fitted to a, dB relative to a. Each channel gets its own lag (within
    ±search) and gain: the module starts the partials of a stereo tone a few samples apart
    depending on the voices they land on, so the channels' relative timing varies per note.
    Returns (dB, gain) with the energy-weighted gain."""
    n = min(len(a), len(b)) - 2 * search
    if n <= 0:
        return 0.0, 1.0
    res, ea_all, gains = 0.0, 0.0, []
    for c in range(a.shape[1]):
        ref = a[search:search + n, c]
        ea = np.sum(ref * ref)
        best = (np.inf, 1.0)
        for lag in range(0, 2 * search + 1):
            seg = b[lag:lag + n, c]
            g = np.sum(ref * seg) / max(np.sum(seg * seg), 1e-30)
            r = np.sum((ref - g * seg) ** 2)
            if r < best[0]:
                best = (r, g)
        res += best[0]
        ea_all += ea
        gains.append((ea, best[1]))
    g = sum(e * gg for e, gg in gains) / max(ea_all, 1e-30)
    return 10 * np.log10(res / max(ea_all, 1e-30) + 1e-30), g


def harmonic_spectrum(x, key, sr, seconds=0.25, fmax=None):
    """Log magnitude of the first `seconds` on a harmonic-number axis (0.5..24 x f0).
    Resampling a source sample scales every frequency, so inside one zone this
    curve stays the same from key to key whatever the phase or fine tuning."""
    m = x[:int(sr * seconds)]
    n = 1 << 16
    w = np.hanning(len(m))[:, None]
    # power summed over the channels: blind to the channels' relative timing
    spec = np.sqrt((np.abs(np.fft.rfft(m * w, n, axis=0)) ** 2).sum(axis=1)) + 1e-12
    freqs = np.fft.rfftfreq(n, 1 / sr)
    f0 = 440 * 2 ** ((key - 69) / 12)
    h = np.linspace(0.5, 24, 2000)
    ok = h * f0 < (fmax or sr / 2 * 0.95)
    db = 20 * np.log10(np.interp(h * f0, freqs, spec))
    db -= db[ok].max()
    return np.where(ok, np.maximum(db, -80), np.nan)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('tone_dir')
    ap.add_argument('--json')
    ap.add_argument('--zone-velocity', type=int, help='velocity for the key-to-key test (default: the loudest)')
    a = ap.parse_args()
    files = glob.glob(os.path.join(a.tone_dir, 'k*_v*.wav'))
    notes = {}
    for f in files:
        m = re.search(r'k(\d+)_v(\d+)\.wav$', f)
        notes[(int(m.group(1)), int(m.group(2)))] = f
    keys = sorted({k for k, _ in notes})
    vels = sorted({v for _, v in notes})
    sr = 32000
    cache = {}

    def seg(k, v, seconds=SEG):
        if (k, v, seconds) not in cache:
            cache[(k, v, seconds)] = segment(load(notes[(k, v)]), sr, seconds)
        return cache[(k, v, seconds)]

    top = vels[-1]
    zv = a.zone_velocity or top
    rows = []
    print(f'{len(keys)} keys x {len(vels)} velocities\n')
    print('key  ' + '  '.join(f'v{v:<3d}null/gain' for v in vels[:-1]) + '   key-1 null (v%d)' % zv)
    for k in keys:
        row = {'key': k, 'velocity': {}, 'adjacent': None}
        cols = []
        for v in vels[:-1]:
            if (k, v) in notes and (k, top) in notes:
                nd, g = null_db(seg(k, top), seg(k, v))
                gain_db = -20 * np.log10(abs(g)) if g else 0
                row['velocity'][v] = {'null_db': round(nd, 1), 'gain_db': round(gain_db, 1)}
                cols.append(f'{nd:6.1f}/{gain_db:5.1f}dB')
            else:
                cols.append(' ' * 15)
        if (k - 1, zv) in notes and (k, zv) in notes:
            lo = seg(k - 1, zv, SEG)
            hi = seg(k, zv, SEG * 1.1)
            down = np.stack([resample_poly(hi[:, c], SEMI_UP, SEMI_DOWN) for c in range(2)], axis=1)
            nd, _ = null_db(lo, down, search=96)
            row['adjacent'] = round(nd, 1)
            d = harmonic_spectrum(seg(k, zv), k, sr) - harmonic_spectrum(seg(k - 1, zv), k - 1, sr)
            row['spectrum_db'] = round(float(np.sqrt(np.nanmean(d * d))), 2)
            cols.append(f'{nd:6.1f}   spec {row["spectrum_db"]:5.2f} dB')
        rows.append(row)
        print(f'{k:3d}  ' + '  '.join(cols))

    # zone boundaries: a jump of the adjacent-key null well above its neighbours
    adj = np.array([r['adjacent'] if r['adjacent'] is not None else np.nan for r in rows])
    med = np.nanmedian(adj)
    spec = np.array([r.get('spectrum_db', np.nan) for r in rows])
    smed = np.nanmedian(spec)
    bounds = [r['key'] for r, sp in zip(rows, spec) if r['adjacent'] is not None and
              (r['adjacent'] > -6 or sp > 3 * smed)]
    print(f'\nadjacent-key null median {med:.1f} dB, spectrum median {smed:.2f} dB; likely zone starts: {bounds}')
    if a.json:
        json.dump({'keys': keys, 'velocities': vels, 'rows': rows, 'zone_starts': bounds}, open(a.json, 'w'), indent=1)


if __name__ == '__main__':
    main()
