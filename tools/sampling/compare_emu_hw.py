#!/usr/bin/env python3
"""Compares two sets of takes of the same plan note by note: the module against the emulation
(or two runs on the module). Both were recorded after the same state normalization
(tools/firmware/emu_probe.py normalize_state / the sampler's calibrate), so what differs is the sound.

    local/venv/bin/python tools/sampling/compare_emu_hw.py local/samples/planned local/samples/emu_validate

Per note: level difference while held at 0.1 / 0.5 / 1 / 2 s (within both holds), the release
rate after each take's own note-off (dB/s, first 30 dB), and the attack spectrum (1/3-octave
shape, dB). Summarised per tone.
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sample_analysis import load  # noqa: E402

SR = 32000


def onset_trim(x):
    a = np.abs(x).max(axis=1)
    return x[int(np.argmax(a > a.max() * 1e-3)):] if a.max() > 0 else x


def level(x, t, w=0.1):
    s = x[int(t * SR):int((t + w) * SR)]
    return 10 * np.log10(np.mean(s ** 2) + 1e-30) if len(s) else None


def release_rate(x, off):
    """dB/s over the first 30 dB after note-off (20 ms blocks)."""
    seg = x[int(off * SR):]
    n = int(0.02 * SR)
    m = len(seg) // n
    if m < 5:
        return None
    db = 10 * np.log10((seg[:m * n] ** 2).reshape(m, n, -1).mean(axis=(1, 2)) + 1e-30)
    idx = np.where(db > db[0] - 30)[0]
    idx = idx[idx < (np.argmax(db < db[0] - 30) if (db < db[0] - 30).any() else m)]
    if len(idx) < 3:
        return None
    return float(-np.polyfit(idx * 0.02, db[idx], 1)[0])


def bands(x):
    m = x[:8192]
    p = (np.abs(np.fft.rfft(m * np.hanning(len(m))[:, None], 8192, axis=0)) ** 2).sum(axis=1)
    f = np.fft.rfftfreq(8192, 1 / SR)
    return np.array([10 * np.log10(p[(f >= 63 * 2 ** (b / 3 - 1 / 6)) & (f < 63 * 2 ** (b / 3 + 1 / 6))].sum() + 1e-30) for b in range(24)])


def holds(tone_dir):
    """file -> hold (s): the take's own (adaptive) or the tone's."""
    t = json.load(open(os.path.join(tone_dir, 'tone.json')))
    out = {}
    for layer in t.get('layers', []):
        for z in layer['zones']:
            out[z['file']] = z.get('hold', t['hold'])
    for k in t.get('keys', []):
        for n in k.get('notes', []):
            out[n['file']] = n.get('hold', t['hold'])
    return t['name'], out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('a', help='takes (e.g. the module)')
    ap.add_argument('b', help='takes to compare with (e.g. the emulation)')
    a = ap.parse_args()
    rows = {}
    for tj in sorted(glob.glob(os.path.join(a.a, '**', 'tone.json'), recursive=True)):
        da = os.path.dirname(tj)
        db_ = os.path.join(a.b, os.path.relpath(da, a.a))
        if not os.path.exists(os.path.join(db_, 'tone.json')):
            continue
        name, ha = holds(da)
        _, hb = holds(db_)
        for f, hold_a in ha.items():
            fa, fb = os.path.join(da, f), os.path.join(db_, f)
            if not (os.path.exists(fa) and os.path.exists(fb)) or f not in hb:
                continue
            xa, xb = onset_trim(load(fa)), onset_trim(load(fb))
            common = min(hold_a, hb[f]) - 0.1
            d = {}
            for t in (0.1, 0.5, 1.0, 2.0):
                if t < common:
                    la, lb = level(xa, t), level(xb, t)
                    if la is not None and lb is not None:
                        d[t] = lb - la
            ra, rb = release_rate(xa, hold_a), release_rate(xb, hb[f])
            sa, sb = bands(xa), bands(xb)
            ok = (sa > sa.max() - 50) | (sb > sb.max() - 50)
            dd = (sb - sa)[ok]
            rows.setdefault(name, []).append({'held': d, 'release': (ra, rb), 'spectrum': float(np.sqrt(((dd - dd.mean()) ** 2).mean()))})
    print(f'{"tone":14s} notes  B-A level at 0.1 / 0.5 / 1 / 2 s (dB, relative to 0.1 s)   release A / B (dB/s)   attack spectrum')
    for name, rs in rows.items():
        def med(t):
            v = [r['held'][t] - r['held'][0.1] for r in rs if t in r['held'] and 0.1 in r['held']]
            return f'{np.median(v):+5.2f}' if v else '   - '
        rel = [r['release'] for r in rs if None not in r['release']]
        ra = np.median([x for x, _ in rel]) if rel else float('nan')
        rb = np.median([y for _, y in rel]) if rel else float('nan')
        print(f'{name[:14]:14s} {len(rs):5d}  {med(0.1)} {med(0.5)} {med(1.0)} {med(2.0)}          {ra:6.1f} / {rb:6.1f}        '
              f'{np.median([r["spectrum"] for r in rs]):.2f} dB')


if __name__ == '__main__':
    main()
