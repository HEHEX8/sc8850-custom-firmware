#!/usr/bin/env python3
"""Checks tools/rom/sc8850_model.py against the firmware (88lib, tools/common/xp_probe.py) on real tones:
what the model predicts from the ROM bytes against what the firmware programs.

    local/venv/bin/python tools/rom/sc8850_validate.py pitch
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_tone_decode as D  # noqa: E402
import sc8850_model as M  # noqa: E402


def voices(seg):
    """Per voice started by the note: {bank: [(t, value)]} (t in s after note-on)."""
    by = {}
    for t, chip, bank, v, val in seg['writes']:
        if t >= seg['on']:
            by.setdefault((chip, v), {}).setdefault(bank, []).append(((t - seg['on']) / X.SR, val & ~1 if bank in (0x1200, 0x1500, 0x1300) else val))
    return {k: r for k, r in by.items() if 0x0000 in r and r[0x0000][0][1] != 0}


def active_partials(d, tone, vel):
    out = []
    for a in D.live_partials(d, tone):
        p = d[a:a + 0x6e]
        if p[0x4f] <= vel <= p[0x51]:
            out.append(p)
    return out


def pitch(a):
    d = D.rom()
    m = json.load(open(D.MAP))
    tones = [t for t in m if t['lsb'] == 4 and t['msb'] == 0][::a.step]
    jobs, lab = [], []
    for t in tones:
        for key in (36, 60, 84):
            jobs.append(D.probe(t, [], key=key, vel=100, hold=0.3, tail=0.02))
            lab.append((t, key))
    errs, bad = [], []
    for (t, key), (segs, _) in zip(lab, X.run_many(jobs)):
        vs = voices(segs['n'])
        got = sorted([v for tt, v in r[0x1200] if tt < 0.28][-1] for r in vs.values() if 0x1200 in r)
        hdr = D.tone_header(d, t)
        pred = sorted(M.pitch_register(p, key, hdr) for p in active_partials(d, t, 100))
        if len(got) != len(pred):
            bad.append((t['name'], key, len(got), len(pred)))
            continue
        e = [(g - q) * 1200 / 16384 for g, q in zip(got, pred)]
        errs += e
        if max(abs(x) for x in e) > 2:
            bad.append((t['name'], key, [round(x, 1) for x in e]))
    errs = np.abs(errs)
    print(f'{len(errs)} voices: |error| median {np.median(errs):.2f} cents, 95% {np.percentile(errs, 95):.2f}, max {errs.max():.1f}')
    for b in bad:
        print(' ', b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('what', choices=['pitch', 'amp'])
    ap.add_argument('--step', type=int, default=3)
    ap.add_argument('--hold', type=float, default=12.0, help='amp: long enough for the envelope to settle')
    a = ap.parse_args()
    {'pitch': pitch, 'amp': amp}[a.what](a)




def amp(a):
    from make_rom_sf2 import velocity_db
    d = D.rom()
    m = json.load(open(D.MAP))
    tones = [t for t in m if t['lsb'] == 4 and t['msb'] == 0][::a.step]
    jobs, lab = [], []
    for t in tones:
        for key, vel in ((36, 100), (60, 127), (84, 64)):
            jobs.append(D.probe(t, [], key=key, vel=vel, hold=a.hold, tail=0.02))
            lab.append((t, key, vel))
    errs, bad = [], []
    for (t, key, vel), (segs, _) in zip(lab, X.run_many(jobs)):
        seg = segs['n']
        vs = voices(seg)
        got = sorted([v for tt, v in r[0x1500] if tt < a.hold - 0.02][-1] for r in vs.values() if 0x1500 in r)
        hdr = D.tone_header(d, t)
        # the velocity through the partial's curve and range (make_rom_sf2.velocity_db)
        pred = sorted(M.amp_register(hdr, p, key, 127) * 10 ** (velocity_db(p, vel) / 20) for p in active_partials(d, t, vel))
        if len(got) != len(pred):
            bad.append((t['name'], key, len(got), len(pred)))
            continue
        e = [20 * np.log10(max(g, 1) / max(q, 1)) for g, q in zip(got, pred)]
        errs += e
        if max(abs(x) for x in e) > 1:
            bad.append((t['name'], key, vel, [round(x, 1) for x in e]))
    errs = np.abs(errs)
    print(f'{len(errs)} voices: |error| median {np.median(errs):.2f} dB, 95% {np.percentile(errs, 95):.2f}')
    for b in bad[:60]:
        print(' ', b)


if __name__ == '__main__':
    main()
