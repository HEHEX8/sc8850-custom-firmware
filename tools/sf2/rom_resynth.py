#!/usr/bin/env python3
"""Proof of concept: a tone rebuilt from the SC-8850's own wave ROM instead of recordings.
The waves, their loops, key zones and velocity layers come straight from the ROMs
(tools/rom/sc8850_wave.py, tools/rom/sc8850_rom.py); what the tone's partial parameters do to them
(level, envelope, filter, fine pitch) is not decoded yet, so it is fitted per key and layer
from takes of the tone (a "full" mode directory, kKKK_vVVV.wav, e.g. the dense Piano 1).

    local/venv/bin/python tools/sf2/rom_resynth.py local/samples/8850Map/000-004-001 \
        --msb 0 --lsb 4 --program 0 --out local/piano1_rom.sf2 --hold 2.5
    local/venv/bin/python tools/sf2/sf2_check.py local/piano1_rom.sf2 local/samples/8850Map/000-004-001

Every key gets its own instrument zones (generators only: they all share the ROM samples),
so the SoundFont holds just the waves the tone uses.
"""
import argparse
import glob
import json
import os
import re
import struct
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sample_analysis import load  # noqa: E402
from sc8850_rom import Rom  # noqa: E402
import sc8850_wave  # noqa: E402
import paths  # noqa: E402
from make_plan import FCS, LP, lowpass, shape_err  # noqa: E402
from make_sf2 import (G_DECAY, G_FC, G_KEYRANGE, G_MODES, G_PAN, G_Q, G_RELEASE, G_ROOT, G_SAMPLEID,  # noqa: E402
                      G_SUSTAIN, G_VELRANGE, SampleStore, timecents, write_sf2)

SR = 32000
DATA_ROM = os.path.join(paths.ROMS, 'sc8850_data.bin')
MAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'local', 'rom', '8850map.json')
G_ATTEN, G_FINE = 48, 52
G_MOD2FC, G_MODDECAY, G_MODSUSTAIN = 11, 28, 29
BLOCK = SR // 50
FIT_FMAX = 10000
WIN, STEP = 4096, 0.1    # above this the module's output rolls off towards Nyquist (not the tone's filter)


def bands(m, n=8192):
    """1/3-octave band levels (dB) of the first n frames; channels power-summed."""
    m = m[:n]
    if m.ndim == 1:
        m = m[:, None]
    p = (np.abs(np.fft.rfft(m * np.hanning(len(m))[:, None], n, axis=0)) ** 2).sum(axis=1)
    f = np.fft.rfftfreq(n, 1 / SR)
    return np.array([10 * np.log10(p[(f >= 63 * 2 ** (b / 3 - 1 / 6)) & (f < 63 * 2 ** (b / 3 + 1 / 6))].sum() + 1e-30)
                     for b in range(24)])


def best_lowpass(ref, tgt):
    """make_plan.best_lowpass on the first len(ref) bands only."""
    n = len(ref)
    best = (shape_err(ref, tgt), None, None)
    for (fc, q), h in LP.items():
        e = shape_err(ref, tgt, h[:n])
        if e < best[0]:
            best = (e, fc, q)
    return best


def power_db(x):
    m = len(x) // BLOCK
    e = (x[:m * BLOCK] ** 2).reshape(m, BLOCK, -1).sum(axis=2)
    return 10 * np.log10(e.mean(axis=1) + 1e-30)


def f0(sig, guess):
    seg = sig[:16000] - sig[:16000].mean()
    ac = np.fft.irfft(np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 1 << 19)) ** 2)
    T = SR / guess
    lo, hi = int(T * 0.93), int(T * 1.07) + 2
    i = lo + int(np.argmax(ac[lo:hi]))
    a, b, c = ac[i - 1], ac[i], ac[i + 1]
    return SR / (i + 0.5 * (a - c) / (a - 2 * b + c))


class Wave:
    """A ROM sample as float plus its loop, and played at a pitch ratio (cubic, looped)."""

    def __init__(self, rom, n):
        self.x, self.loop, self.info = sc8850_wave.sample(rom, n)
        self.root = self.info['root']

    def play(self, ratio, seconds):
        n = int(seconds * SR)
        pos = np.arange(n) * ratio
        L = len(self.x)
        body = L - self.loop
        idx = np.where(pos < L, pos, self.loop + np.mod(pos - self.loop, body))
        i = np.floor(idx).astype(np.int64)
        fr = idx - i
        ext = np.concatenate([self.x, self.x[self.loop:self.loop + 4]])
        return (1 - fr) * ext[i] + fr * ext[i + 1]


def zone_for(partial, key):
    for z in partial['zones']:
        if z['lo'] <= key <= z['hi']:
            return z


def active(partial, vel):
    a, b, c, d = partial['velocity']
    return min(a, b) <= vel <= max(c, d)


def fit_take(hw, parts, key, hold, pitch):
    """hw (frames × 2) against the ROM partials played at `key`, window by window (WIN frames
    every STEP s while held): the low-pass that turns the ROM wave's spectrum into the take's
    (the Q from the attack, the cutoff per window) and the level left once that filter is
    applied. Returns the start level (dB), its decay (dB/s), the release (dB/s), the cutoff
    path fitted as the SoundFont modulation envelope draws it (cutoff at note-on c0, falling
    linearly to cf over d seconds, cents), Q, and the L/R spread: the angle each partial is
    panned by from its own side (radians)."""
    on = int(np.argmax(np.abs(hw).max(axis=1) > np.abs(hw).max() * 1e-3))
    hw = hw[on:]
    raw = np.zeros((int((hold + 1.5) * SR), 2))
    for p, w in parts:
        ch = 1 if p['msName'].rstrip().endswith('R') else 0
        raw[:, ch] += w.play(2 ** ((key - w.root) / 12 + pitch.get(w.info['number'], 0.0) / 1200), hold + 1.5)
    nb = int(np.sum(63 * 2 ** (np.arange(24) / 3) < FIT_FMAX))
    ts = np.arange(0.0, hold - WIN / SR, STEP)
    q = None
    cs, gs, hs = [], [], []
    for t0 in ts:
        i = int(t0 * SR)
        hb, rb = bands(hw[i:], WIN)[:nb], bands(raw[i:], WIN)[:nb]
        if q is None:
            _, fc, q = best_lowpass(rb, hb)
            q = q or 0.707
        else:
            fc = min(((shape_err(rb, hb, LP[(f, q)][:nb]), f) for f in FCS))[1]
        fc = fc or 20000.0
        filt = rb + lowpass(fc, q)[:nb]
        H = 10 * np.log10(np.sum(10 ** (hb / 10)))
        cs.append(cents_of(fc))
        gs.append(H - 10 * np.log10(np.sum(10 ** (filt / 10))))
        hs.append(H)
    cs, gs, hs = np.array(cs), np.array(gs), np.array(hs)
    live = hs > hs.max() - 60
    start = float(gs[0])
    decay = float(-np.polyfit(ts[live], gs[live], 1)[0]) if live.sum() > 3 else 0.0
    # cutoff path: least squares for (c0, cf) per decay time
    best = None
    for d in np.geomspace(0.05, 40, 60):
        env = np.clip(1 - ts / d, 0, 1)
        A = np.stack([env, 1 - env], axis=1)[live]
        sol, *_ = np.linalg.lstsq(A, cs[live], rcond=None)
        err = float(np.sum((A @ sol - cs[live]) ** 2))
        if best is None or err < best[0]:
            best = (err, sol[0], sol[1], d)
    _, c0, cf, d = best
    hp = power_db(hw)
    t = np.arange(len(hp)) * BLOCK / SR
    rel_t = (t >= hold + 0.02) & (t < hold + 1.4) & (hp > hp[int(hold * 50)] - 40)
    rel = float(-np.polyfit(t[rel_t], hp[rel_t], 1)[0]) if rel_t.sum() > 3 else 60.0
    corr = lambda x: np.corrcoef(x[:8192, 0], x[:8192, 1])[0, 1]
    c, r0 = corr(hw), corr(raw)
    s2 = np.clip((c - r0) / (1 - r0 * c), 0, 1)
    return {'start': start, 'decay': decay, 'release': rel, 'c0': float(c0), 'cf': float(cf), 'd': float(d),
            'q': q, 'spread': float(np.arcsin(s2) / 2)}


def cents_of(hz):
    return 1200 * np.log2(hz / 8.176)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('takes')
    ap.add_argument('--msb', type=int, default=0)
    ap.add_argument('--lsb', type=int, default=4)
    ap.add_argument('--program', type=int, default=0)
    ap.add_argument('--hold', type=float, default=2.5)
    ap.add_argument('--out', required=True)
    ap.add_argument('--atten-scale', type=float, default=1.0,
                    help='divide initialAttenuation by this (FluidSynth scales the generator by 0.4)')
    a = ap.parse_args()

    tone = next(t for t in json.load(open(MAP)) if (t['msb'], t['lsb'], t['program']) == (a.msb, a.lsb, a.program))
    rom = Rom(DATA_ROM)
    waves = {}

    def wave(n):
        if n not in waves:
            waves[n] = Wave(rom, n)
        return waves[n]

    takes = {}
    for f in glob.glob(os.path.join(a.takes, 'k*_v*.wav')):
        m = re.search(r'k(\d+)_v(\d+)\.wav$', f)
        takes[(int(m.group(1)), int(m.group(2)))] = f
    keys = sorted({k for k, _ in takes})

    # layers: partials grouped by their velocity range (a record's L/R pair)
    layers = {}
    for p in tone['partials']:
        a_, b_, c_, d_ = p['velocity']
        layers.setdefault((min(a_, b_), max(c_, d_)), []).append(p)
    layers = sorted(layers.items())

    # 1. pitch per ROM sample: the takes against the sample itself
    pitch = {}
    for k, v in sorted(takes):
        for (lo, hi), parts in layers:
            if not lo <= v <= hi:
                continue
            hw = load(takes[(k, v)]).sum(axis=1)
            on = int(np.argmax(np.abs(hw) > np.abs(hw).max() * 1e-3))
            guess = 440 * 2 ** ((k - 69) / 12)
            for p in parts:
                w = wave(zone_for(p, k)['sample'])
                try:
                    c = 1200 * np.log2(f0(hw[on + 1600:], guess) / f0(w.play(2 ** ((k - w.root) / 12), 1.0)[1600:], guess))
                except (ValueError, ZeroDivisionError):
                    continue
                if abs(c) < 60:
                    pitch.setdefault(w.info['number'], []).append(c)
    pitch = {n: float(np.median(c)) for n, c in pitch.items()}

    # 2. level, envelope and filter per take
    fits = {}
    for (k, v), path in sorted(takes.items()):
        for li, ((lo, hi), parts) in enumerate(layers):
            if lo <= v <= hi:
                ps = [(p, wave(zone_for(p, k)['sample'])) for p in parts]
                fits[(k, v)] = (li, fit_take(load(path), ps, k, a.hold, pitch))
        print(f'fit k{k} v{v}', fits[(k, v)][1] if (k, v) in fits else '-', file=sys.stderr)

    # 3. per layer: velocity amounts (attenuation, cutoff) from the takes inside each layer
    store_dir = tempfile.mkdtemp()
    store = SampleStore(store_dir)
    sids = {}
    for n, w in sorted(waves.items()):
        d = np.concatenate([w.x, w.x[w.loop:w.loop + 8]])
        corr = int(round(pitch.get(n, 0.0)))
        sids[n] = store.add(f'SC8850 w{n}', d, SR, w.root, (w.loop, len(w.x)), 0, 1)
        # chPitchCorrection lives in the header: patch it (byte 41 of the 46)
        h = bytearray(store.headers[sids[n]])
        h[41] = corr & 0xFF
        store.headers[sids[n]] = bytes(h)

    zones = []
    top_start = max(f['start'] for _, f in fits.values())
    for li, ((lo, hi), parts) in enumerate(layers):
        vels = sorted({v for (k, v), (l2, _) in fits.items() if l2 == li})
        top = vels[-1]
        att_amt, fc_amt = [], []
        for k in keys:
            if (k, top) not in fits:
                continue
            ft = fits[(k, top)][1]
            for v in vels[:-1]:
                if (k, v) in fits:
                    fv = fits[(k, v)][1]
                    att_amt.append((ft['start'] - fv['start']) / (40 * np.log10(top / v)) * 960)
                    fc_amt.append((fv['c0'] - ft['c0']) / ((top - v) / 127))
        amt = int(np.clip(np.median(att_amt), 0, 1440)) if att_amt else 960
        famt = int(np.clip(np.median(fc_amt), -12000, 0)) if fc_amt else 0
        print(f'layer {lo}-{hi}: velocity->attenuation {amt} cB, velocity->cutoff {famt} cents', file=sys.stderr)
        for i, k in enumerate(keys):
            ft = fits[(k, top)][1]
            klo = 0 if i == 0 else k
            khi = 127 if i == len(keys) - 1 else k
            atten_db = (top_start - ft['start']) - amt / 960 * 40 * np.log10(127 / top)
            shift = -famt * (1 - top / 127)       # the velocity modulator counts from 127
            peak = ft['q'] / np.sqrt(1 - 1 / (4 * ft['q'] ** 2)) if ft['q'] > 0.7072 else 1.0
            dec = ft['decay']
            spread = np.median([fits[(k2, v2)][1]['spread'] for (k2, v2), (l2, _) in fits.items() if l2 == li])
            pan_amt = int(round(500 - spread / (np.pi / 2) * 1000))
            for p in parts:
                z = zone_for(p, k)
                pan = pan_amt if p['msName'].rstrip().endswith('R') else -pan_amt
                gens = [(G_KEYRANGE, klo | khi << 8), (G_VELRANGE, lo | hi << 8), (G_PAN, pan),
                        (G_ATTEN, int(round(max(atten_db, 0) * 10 / a.atten_scale))),
                        (G_FC, int(round(np.clip(ft['cf'] + shift, 1500, 13500)))),
                        (G_MOD2FC, int(round(np.clip(ft['c0'] - ft['cf'], -12000, 12000)))),
                        (G_MODDECAY, timecents(ft['d'])), (G_MODSUSTAIN, 1000),
                        (G_Q, int(round(200 * np.log10(peak)))),
                        (G_RELEASE, timecents(96 / max(ft['release'], 1.0)))]
                if dec > 0.3:
                    gens += [(G_DECAY, timecents(96 / dec)), (G_SUSTAIN, 960)]
                gens += [(G_MODES, 1), (G_ROOT, z['root']), (G_SAMPLEID, sids[z['sample']])]
                fmod = [struct.pack('<HHhHH', 0x0102, G_FC, famt, 0, 0)]
                zones.append((gens, amt, fmod))

    t = {'id': 'rom', 'name': tone['name'] + ' ROM', 'drum': False, 'msb': a.msb, 'program': a.program}
    write_sf2(a.out, 'SC-8850 ROM resynthesis', [t], {'rom': zones}, store)
    print(f'{a.out}: {len(waves)} ROM samples, {sum(len(w.x) for w in waves.values())} frames, '
          f'{len(zones)} zones, {os.path.getsize(a.out) / 1e6:.1f} MB')


if __name__ == '__main__':
    main()
