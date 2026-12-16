#!/usr/bin/env python3
"""Which recorded zones and velocity layers a SoundFont can do without: decided from the ROM
(the tone's partial parameters, tools/rom/sc8850_model.py), then checked on the recordings.

    local/venv/bin/python tools/sf2/zone_merge.py "/Volumes/.../samples/planned_hw" -o local/samples/merge.json
    local/venv/bin/python tools/sf2/make_sf2.py ... --merge local/samples/merge.json

The sampling plan (tools/sampling/make_plan.py) records a zone every few keys and several velocity layers,
because it cannot know which of them the module plays the same. The ROM can:

Zones (same ROM sample for every sounding partial, pitch keyfollow 100 %): one recording played
d semitones away from its key is the whole take sped up by 2^(d/12), so what the module keeps
fixed while the sample is transposed comes out wrong. Compared on the model at every key the
merged zone covers, over the first seconds of the note:
- level: the TVA envelope, time-scaled, against the key's own (bias and time keyfollow included)
- filter: the TVF cutoff baked into the take moves with it by d, the module's by its bias only
- pitch envelope, time-scaled
- LFOs: their rate goes up by the same factor (limits d when a tone has one)
Velocity layers (same partials sounding): the SoundFont scales level with velocity and can close a
low-pass with it (one modulator per layer); what else the velocity changes (envelope times,
the TVF envelope's movement) must stay within the tolerances.

Each merge the ROM allows is then checked on the takes it replaces: the kept take transposed
(or, for layers, filtered by the fitted modulator) against the dropped one, as 1/3-octave shapes
and level curves. The report lists where the ROM and the recordings disagree.
"""
import argparse
import fnmatch
import glob
import json
import os
import sys
from fractions import Fraction
from multiprocessing import Pool

import numpy as np
from scipy.signal import resample_poly

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_model as M  # noqa: E402
import sc8850_tone_decode as D  # noqa: E402
import sc8850_wave as W  # noqa: E402
from make_rom_sf2 import (tone_bytes, tvf_env, pitch_env, velocity_db, damping, cutoff_limit,  # noqa: E402
                          lfo1_pitch_cents, xp_cutoff, T_GRID)
from sample_analysis import load  # noqa: E402

F = np.array([63 * 2 ** (b / 3) for b in range(24)])
QS = (0.707, 1.0, 1.4, 2.0)
EVAL = (T_GRID >= 0.02) & (T_GRID <= 2.5)        # the part of a take the SoundFont plays (up to its loop)


# ---- ROM model -----------------------------------------------------------------------------
G24 = 40 * 2 ** (np.arange(205) / 24)              # 1/24-octave grid the spectra are kept on
BAND = np.round(3 * np.log2(G24 / 63)).astype(int)
TIMES = np.arange(0.04, 2.5, 0.02)                 # level curve frames (as the takes' 20 ms), up to the loop
WINDOWS = ((0.1, 0.2), (0.4, 0.8, 1.2))            # attack and body, as Take.bands
_SPEC = {}
# Envelope time factor applied to the model's time tables (measured on the instrumented emulator,
# whose voice-control tick is 100 Hz); the hardware takes match them at 1.0. (An earlier 1.16
# "the module is slower" came from comparing against 88EmuCli 2.2.25, which ticks at 125 Hz.)
TIME_SCALE = 1.0
_H2 = {}


def sounding(p, vel):
    """The firmware starts a partial's voice for velocities +0x4f..+0x51 (+0x50/+0x52 are the levels
    those two velocities map to, tools/make_rom_sf2.velocity_db)."""
    return p[0x4f] <= vel <= p[0x51]


def lfo_strength(hdr, p):
    """Largest LFO effect of a partial: (pitch cents, filter cents, level dB)."""
    s16 = lambda o: abs(int.from_bytes(p[o:o + 2], 'big', signed=True))
    pitch = filt = amp = 0.0
    if int.from_bytes(hdr[8:10], 'big'):
        pitch = abs(lfo1_pitch_cents(p[0x15]))
        filt = s16(0x34) * 0.389
        amp = 20 * np.log10(1 + 0.0306 * s16(0x56) / 1000)
    if int.from_bytes(p[8:10], 'big'):
        pitch = max(pitch, s16(0x16) * 0.0938)
        filt = max(filt, s16(0x36) * 0.389)
        amp = max(amp, 20 * np.log10(1 + 0.0306 * s16(0x58) / 1000))
    return pitch, filt, amp


class RomSample:
    """A ROM sample as the XP plays it (loops unrolled and repeated): its energy per 10 ms and
    its spectrum per 1/24 octave over any stretch, both in the sample's own time (32 kHz)."""
    BLOCK = 320

    def __init__(self, n):
        x, loop = W.playable(M.rom(), n)
        need = 32000 * 8
        if loop and len(x) < need:
            ls, le = loop
            reps = -(-(need - len(x)) // (le - ls))
            x = np.concatenate([x[:le]] + [x[ls:le]] * reps)
        self.x = x - x[:min(len(x), 32000)].mean() if len(x) else x
        m = len(self.x) // self.BLOCK
        self.energy = (self.x[:m * self.BLOCK] ** 2).reshape(m, self.BLOCK).mean(axis=1) if m else np.zeros(1)
        self.cache = {}

    def env(self, tau):
        """Energy at sample times tau (s); 0 past a one-shot's end."""
        return np.interp(np.asarray(tau) * 32000 / self.BLOCK, np.arange(len(self.energy)), self.energy, right=0.0)

    def spectrum(self, t0, t1):
        """Normalised energy per 1/24 octave of the stretch t0..t1 (s, sample time)."""
        k = (round(t0, 2), round(t1, 2))
        if k not in self.cache:
            seg = self.x[int(t0 * 32000):max(int(t1 * 32000), int(t0 * 32000) + 2048)]
            e = np.zeros(len(G24))
            if len(seg) >= 256:
                P = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
                f = np.fft.rfftfreq(len(seg), 1 / 32000)
                idx = np.round(24 * np.log2(np.maximum(f, 1) / 40)).astype(int)
                ok = (idx >= 0) & (idx < len(G24))
                np.add.at(e, idx[ok], P[ok])
            self.cache[k] = e / max(e.sum(), 1e-30)
        return self.cache[k]


def rom_sample(n):
    if n not in _SPEC:
        _SPEC[n] = RomSample(n)
    return _SPEC[n]


def filter_power(ftype, reg, damp):
    """|H|^2 on G24 of the XP state-variable filter (low-, high- or band-pass output)."""
    k = (ftype, int(reg) >> 6, round(damp, 3))
    if k not in _H2:
        f = min(2.0 ** ((reg - 0x38000) / 16384) * 0.5, 1.9)
        z1 = np.exp(-2j * np.pi * G24 / 32000)
        a11, a12, a21, a22 = 1 - z1, -f * z1, f, 1 - z1 + f * damp * z1
        det = a11 * a22 - a12 * a21
        L, B = -a12 * f / det, a11 * f / det
        H = {1: 1 - L - damp * z1 * B, 2: B}.get(ftype, L)
        _H2[k] = np.abs(H) ** 2
    return _H2[k]


class Partial:
    def __init__(self, hdr, p, key, vel):
        self.ftype = p[0x31]
        amp = M.amp_register(hdr, p, key, 127, env_level=127) * 10 ** (velocity_db(p, vel) / 20)
        self.amp = amp * M.envelope_curve(M.tva_envelope(p, key, vel), T_GRID, np.inf)
        k = M.zone_key(p, key)
        ms = int.from_bytes(p[2:4], 'big')
        ratio = 2 ** ((M.pitch_register(p, key, hdr) - 0x38000) / 16384)
        self.sample_no = M.zone(ms, k)['sample']
        self.sample, self.ratio = rom_sample(self.sample_no), ratio
        self.specs = {}
        self.pitch = pitch_env(p, key, vel)[0]
        self.filtered = self.ftype in (0, 1, 2, 5, 6)
        if self.filtered:
            res = p[0x30] if self.ftype != 6 else 128
            self.lim = cutoff_limit(min(res, 127))
            self.damp = (lambda r: 2.0) if self.ftype == 6 else (lambda r: damping(res, r))
            self.reg = xp_cutoff(M.cutoff_register(p, key) + tvf_env(p, key, vel)[0] * M.UNITS, self.lim)

    def content(self, t, win):
        """Sample energy at output time t and its spectrum over window `win` (output times),
        on G24 at this key's pitch."""
        if win not in self.specs:
            e = self.sample.spectrum(min(win) * self.ratio - 0.05, max(win) * self.ratio + 0.05)
            self.specs[win] = np.interp(np.log2(G24 / self.ratio), np.log2(G24), e, left=0, right=0)
        return float(self.sample.env(t * self.ratio)), self.specs[win]

    def shaping(self, t, s=1.0, shift=0.0):
        """TVA amplitude^2 and filter |H|^2 at time t of this partial's envelopes sped up by s;
        shift: pitch units the whole take is transposed by (moves the baked filter with it)."""
        a = np.interp(t * s / TIME_SCALE, T_GRID, self.amp) ** 2
        if not self.filtered:
            return a, 1.0
        r = float(np.interp(t * s / TIME_SCALE, T_GRID, self.reg))
        return a, filter_power(self.ftype, min(r + shift, 0x3c000), self.damp(r))


class Model:
    """A tone's partials on the ROM model at (key, velocity)."""

    def __init__(self, hdr, parts):
        self.hdr, self.parts = hdr, parts
        self.cache = {}
        self.unknown_filter = any(p[0x31] not in (0, 1, 2, 3, 5, 6) for p in parts)
        self.lfo = np.max([lfo_strength(hdr, p) for p in parts], axis=0)

    def partials(self, vel):
        return [i for i, p in enumerate(self.parts) if sounding(p, vel)]

    def at(self, key, vel):
        k = (key, vel)
        if k not in self.cache:
            try:
                self.cache[k] = [Partial(self.hdr, self.parts[i], key, vel) for i in self.partials(vel)]
            except (TypeError, KeyError, IndexError, StopIteration):
                self.cache[k] = None                    # a zone the model cannot place (no sample root)
        if self.cache[k] is None:
            raise Unmodelled(f'key {key} velocity {vel}')
        return self.cache[k]


class Unmodelled(Exception):
    pass


def sound(here, env=None, s=1.0, shift=0.0):
    """(level curve dB on TIMES, [1/3-octave dB per window]) of a key's partials `here`; env:
    the partials whose envelopes and filter a transposed take baked in (sped up by s, filter
    moved by shift), the sample content being the key's own either way."""
    env = env or here

    def power(t, win):
        tot = 0.0
        for h, e in zip(here, env):
            en, spec = h.content(t, win)
            a, H2 = e.shaping(t, s, shift)
            tot = tot + a * en * spec * H2
        return tot

    level = np.array([10 * np.log10(np.sum(power(t, WINDOWS[0] if t < 0.3 else WINDOWS[1])) + 1e-30) for t in TIMES])
    bands = []
    for win in WINDOWS:
        e = sum(power(t, win) for t in win)
        b = np.zeros(24)
        ok = (BAND >= 0) & (BAND < 24)
        np.add.at(b, BAND[ok], e[ok])
        bands.append(10 * np.log10(b + 1e-30))
    return level, bands


def pitch_error(p0s, p1s, s, loud):
    t = T_GRID / TIME_SCALE
    return max((np.abs(np.interp(t * s, T_GRID, a.pitch) - np.interp(t, T_GRID, b.pitch))[loud].max()
                for a, b in zip(p0s, p1s)), default=0.0)


def rom_zone_error(m, vel, rec_key, key):
    """The take at rec_key transposed to key against the module at key: (shape dB, level dB,
    pitch semitones), measured as the takes are compared."""
    d = key - rec_key
    s = 2 ** (d / 12)
    here, there = m.at(key, vel), m.at(rec_key, vel)
    if [p.sample_no for p in here] != [p.sample_no for p in there]:
        return 99.0, 99.0, 99.0                    # another ROM sample: a take cannot stand in
    ref_l, ref_b = sound(here)
    got_l, got_b = sound(here, there, s, d * M.UNITS)
    sh = max(shape_err(a, b) for a, b in zip(got_b, ref_b))
    loud = EVAL & (np.interp(T_GRID, TIMES, ref_l) > ref_l.max() - 30)
    return sh, level_err(got_l, ref_l), pitch_error(there, here, s, loud) if loud.any() else 0.0


def rom_layer_error(m, key, v_top, v):
    """The take at v_top standing in for v at one key, with the best static low-pass and the
    level offset left to the SoundFont: (shape dB, level dB, pitch semitones)."""
    top, low = m.at(key, v_top), m.at(key, v)
    tl, tb = sound(top)
    ll, lb = sound(low)
    sh = min(max(shape_err(a, b, h) for a, b in zip(tb, lb)) for h in [0.0] + list(LP.values()))
    loud = EVAL & (np.interp(T_GRID, TIMES, ll) > ll.max() - 30)
    return sh, level_err(tl, ll, offset=False), pitch_error(top, low, 1.0, loud) if loud.any() else 0.0


# ---- recordings ------------------------------------------------------------------------------
class Take:
    """A recording's features: level curve (dB, 20 ms) from the onset and 1/3-octave shapes of
    the attack (50-300 ms) and the body (0.3-1.5 s)."""
    WIN = 0.02

    def __init__(self, x, sr, hold=None):
        a = np.abs(x).max(axis=1)
        self.empty = a.max() <= 0
        if self.empty:
            return
        on = int(np.argmax(a > a.max() * 1e-3))
        # up to where the SoundFont loops, and only while the key was held
        x = x[on:on + int(min(2.5, hold - 0.05 if hold else 2.5) * sr)]
        n = int(sr * self.WIN)
        m = len(x) // n
        e = (x[:m * n] ** 2).sum(axis=1).reshape(m, n).mean(axis=1)
        self.level = 10 * np.log10(e + 1e-20)
        self.bands = [self._bands(x[int(t0 * sr):int(t1 * sr)], sr) for t0, t1 in ((0.05, 0.3), (0.3, 1.5))]

    @staticmethod
    def _bands(seg, sr):
        if len(seg) < 256:
            return None
        spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))[:, None], axis=0)) ** 2
        spec = spec.sum(axis=1)
        f = np.fft.rfftfreq(len(seg), 1 / sr)
        out = []
        for fc in F:
            m = (f >= fc * 2 ** (-1 / 6)) & (f < fc * 2 ** (1 / 6))
            out.append(spec[m].sum() if m.any() else 0.0)
        return 10 * np.log10(np.array(out) + 1e-20)


def shape_err(ref, tgt, h=0.0):
    ok = (ref > ref.max() - 30) | (tgt > tgt.max() - 30)     # bands that matter (not between harmonics)
    d = (tgt - ref - h)[ok]
    return float(np.sqrt(((d - d.mean()) ** 2).mean()))


def smooth_db(x, frames=10):
    """Level curve averaged over 200 ms (in energy): beating and chorus-like movement out."""
    e = 10 ** (np.asarray(x) / 10)
    k = min(frames, len(e))
    return 10 * np.log10(np.convolve(e, np.ones(k) / k, mode='same') + 1e-30)


def level_err(ref, tgt, offset=True):
    n = min(len(ref), len(tgt))
    r, t = smooth_db(ref[:n]), smooth_db(tgt[:n])
    w = t > t.max() - 30
    w[:2] = False                                   # the first 40 ms: onset detection jitter
    if not w.any():
        return 0.0
    d = (r - t)[w]
    if not offset:
        d = d - np.median(d)
    return float(np.percentile(np.abs(d), 90))


class Takes:
    def __init__(self, tone):
        self.tone, self.sr, self.cache = tone, tone['sampleRate'], {}

    def raw(self, f):
        return load(os.path.join(self.tone['_dir'], f))

    def get(self, z, semis=0):
        f = z['file']
        k = (f, semis)
        if k not in self.cache:
            x = self.raw(f)
            if semis:
                # played `semis` higher: the take sped up by 2^(semis/12)
                r = Fraction(2 ** (-semis / 12)).limit_denominator(200)
                x = resample_poly(x[:int(4 * self.sr)], r.numerator, r.denominator, axis=0)
            hold = z.get('hold', self.tone.get('hold'))
            self.cache[k] = Take(x, self.sr, hold / 2 ** (semis / 12) if hold else None)
        return self.cache[k]


def rec_zone_error(takes, kept, z):
    """(shape dB, level dB): the kept zone's take transposed to z's key against z's own."""
    a = takes.get(kept, z['root'] - kept['root'])
    b = takes.get(z)
    if a.empty or b.empty:
        return (0.0, 0.0) if a.empty and b.empty else (99.0, 99.0)
    sh = max((shape_err(x, y) for x, y in zip(a.bands, b.bands) if x is not None and y is not None), default=0.0)
    return sh, level_err(a.level, b.level)


# ---- velocity filter (SoundFont modulator, as tools/sampling/make_plan.py) ---------------------------
def mod_curve(x, kind):
    x = np.clip(x, 0, 1)
    if kind == 'linear':
        return x
    if kind == 'concave':
        return np.where(x < 1, np.clip(-(40 / 96) * np.log10(np.maximum(1 - x, 1e-9)), 0, 1), 1.0)
    return 1 - mod_curve(1 - x, 'concave')


def lowpass(fc, q):
    return -10 * np.log10((1 - (F / fc) ** 2) ** 2 + (F / (fc * q)) ** 2)


LP = {(fc, q): lowpass(fc, q) for fc in np.geomspace(100, 20000, 60) for q in QS}


def fit_layer_filter(pairs, top):
    """One velocity-to-cutoff modulator for all zones of a merged layer. pairs: [(v, top bands,
    v bands)]. Returns (worst shape error dB without, filter dict or None, worst with it)."""
    plain = max(shape_err(a, b) for _, a, b in pairs)
    best = None
    for kind in ('linear', 'concave', 'convex'):
        for q in QS:
            for amount in range(-12000, 1, 150):
                worst = 0.0
                for v, a, b in pairs:
                    cents = 13500 + amount * float(mod_curve((top - v) / top, kind))
                    fc = 8.176 * 2 ** (cents / 1200)
                    worst = max(worst, shape_err(a, b, lowpass(fc, q) if fc < 16000 else 0.0))
                    if best is not None and worst >= best[3]:
                        break
                if best is None or worst < best[3]:
                    best = (amount, kind, q, worst)
    if best is None or best[3] >= plain - 0.1:
        return plain, None, plain
    amount, kind, q, worst = best
    return plain, {'amount': amount, 'curve': kind, 'q': q, 'errDb': round(worst, 2), 'fromVelocity': top}, worst


# ---- merging ---------------------------------------------------------------------------------
class Merger:
    def __init__(self, a):
        self.a = a
        self.stats = {'rom_ok_rec_ok': 0, 'rom_ok_rec_no': 0, 'rom_no_rec_ok': 0, 'rom_no_rec_no': 0}
        self.disagree = []

    def note(self, tone, what, rom_ok, rec_ok, detail):
        self.stats[f"rom_{'ok' if rom_ok else 'no'}_rec_{'ok' if rec_ok else 'no'}"] += 1
        if rom_ok != rec_ok:
            self.disagree.append({'tone': tone['id'], 'name': tone['name'], 'what': what,
                                  'rom': 'merge' if rom_ok else 'keep', 'recordings': 'merge' if rec_ok else 'keep',
                                  **detail})

    def lfo_limit(self, m):
        """Largest transposition the tone's LFOs allow (their baked rate moves with it)."""
        pitch, filt, amp = m.lfo
        return self.a.lfo_shift if pitch >= 5 or filt >= 100 or amp >= 0.5 else self.a.max_shift

    def zone_rom_ok(self, m, vel, kept, zones):
        a = self.a
        if m.unknown_filter:
            return False, {'filter': 'type not modelled'}
        limit = min(self.lfo_limit(m), a.max_shift)
        for z in zones:
            for key in range(max(z['lo'], 21), min(z['hi'], 108) + 1):
                d = abs(key - kept['root'])
                if d > limit:
                    return False, {'key': key, 'shift': d, 'limit': limit}
                try:
                    sh, lv, ep = rom_zone_error(m, vel, kept['root'], key)
                except Unmodelled:
                    return False, {'key': key, 'model': 'no sample'}
                if sh > a.shape_db or lv > a.level_db or ep > a.pitch_st:
                    return False, {'key': key, 'shapeDb': round(sh, 2), 'levelDb': round(lv, 2), 'pitchSt': round(ep, 3)}
        return True, {}

    def zone_rec_ok(self, takes, kept, zones):
        worst = (0.0, 0.0)
        for z in zones:
            if z is kept:
                continue
            sh, lv = rec_zone_error(takes, kept, z)
            worst = (max(worst[0], sh), max(worst[1], lv))
        return worst[0] <= self.a.shape_db and worst[1] <= self.a.level_db, worst

    def merge_zones(self, tone, m, takes, layer, kf_ok):
        """Runs of neighbouring zones (same ROM sample) played by one take."""
        zs = layer['zones']
        vel = layer['velocity']
        out, i = [], 0
        while i < len(zs):
            run, kept = [zs[i]], zs[i]
            j = i + 1
            while kf_ok and j < len(zs) and zs[j]['source'] == zs[i]['source']:
                cand = run + [zs[j]]
                choice = None
                for k in sorted(cand, key=lambda z: max(abs(z['root'] - c['root']) for c in cand)):
                    rom_ok, rd = self.zone_rom_ok(m, vel, k, cand)
                    rec_ok, (sh, lv) = self.zone_rec_ok(takes, k, cand)
                    if k is cand[len(cand) // 2] or rom_ok:
                        self.note(tone, f"v{vel} keys {cand[0]['lo']}-{cand[-1]['hi']} from k{k['root']}",
                                  rom_ok, rec_ok, {**rd, 'recShapeDb': round(sh, 2), 'recLevelDb': round(lv, 2)})
                    if rom_ok and rec_ok:
                        choice = k
                        break
                if choice is None:
                    break
                run, kept = cand, choice
                j += 1
            out.append({**kept, 'lo': run[0]['lo'], 'hi': run[-1]['hi'],
                        'merged': [z['file'] for z in run if z is not kept]})
            i = j
        return out

    def merge_layers(self, tone, m, takes):
        """Neighbouring velocity layers played by the upper one's takes (same partials sounding)."""
        a = self.a
        layers = sorted(tone['layers'], key=lambda l: -l['hi'])
        out = []
        i = 0
        while i < len(layers):
            top = layers[i]
            group, filt = [top], top.get('filter')
            j = i + 1
            while j < len(layers):
                cand = group + [layers[j]]
                v_top = top['velocity']
                same = not m.unknown_filter and all(m.partials(l['velocity']) == m.partials(v_top) for l in cand)
                rom_ok, rd = same, {}
                if same:
                    for l in cand[1:]:
                        for z in top['zones']:
                            key = int(np.clip(z['root'], 21, 108))
                            try:
                                sh, lv, ep = rom_layer_error(m, key, v_top, l['velocity'])
                            except Unmodelled:
                                sh, lv, ep = 99.0, 99.0, 99.0
                            if sh > a.shape_db or lv > a.level_db or ep > a.pitch_st:
                                rom_ok = False
                                rd = {'key': key, 'velocity': l['velocity'], 'shapeDb': round(sh, 2),
                                      'levelDb': round(lv, 2), 'pitchSt': round(ep, 3)}
                                break
                        if not rom_ok:
                            break
                else:
                    rd = {'partials': 'change'}
                # recordings: same keys, top take against each lower layer's (shape via the filter, level shape)
                pairs, lvl = [], 0.0
                by_root = [{z['root']: z for z in l['zones']} for l in cand]
                for z in top['zones']:
                    tt = takes.get(z)
                    if tt.empty:
                        continue
                    for l, zr in zip(cand[1:], by_root[1:]):
                        lz = zr.get(z['root'])
                        if lz is None:
                            continue
                        lt = takes.get(lz)
                        if lt.empty:
                            continue
                        for x, y in zip(tt.bands, lt.bands):
                            if x is not None and y is not None:
                                pairs.append((l['velocity'], x, y))
                        lvl = max(lvl, level_err(tt.level, lt.level, offset=False))
                rec_filter, err = None, 0.0
                if pairs and same:
                    _, rec_filter, err = fit_layer_filter(pairs, v_top)
                rec_ok = same and err <= a.shape_db and lvl <= a.level_db
                self.note(tone, f"layers {cand[-1]['lo']}-{top['hi']} from v{v_top}", rom_ok, rec_ok,
                          {**rd, 'recShapeDb': round(err, 2), 'recLevelDb': round(lvl, 2)})
                if not (rom_ok and rec_ok):
                    break
                group, filt = cand, rec_filter
                j += 1
            merged = {**top, 'lo': group[-1]['lo'], 'filter': filt} if len(group) > 1 else dict(top)
            if merged.get('filter') is None:
                merged.pop('filter', None)
            if len(group) > 1:
                merged['mergedLayers'] = [[l['lo'], l['hi']] for l in group[1:]]
            out.append(merged)
            i = j
        return sorted(out, key=lambda l: l['lo'])

    def tone(self, tone, rom_tones):
        """The tone's layers with merged zones, or None when the ROM map lacks it."""
        msb, lsb, prog = tone['msb'], tone['lsb'], tone['program']
        rt = next((t for t in rom_tones if (t['msb'], t['lsb'], t['program']) == (msb, lsb, prog)), None)
        if rt is None:
            return None
        hdr, parts = tone_bytes(D.rom(), rt)
        m = Model(hdr, parts)
        try:
            m.at(60, 127)
        except Unmodelled:
            m.unknown_filter = True                     # a partial the model cannot place: keep as recorded
        takes = Takes(tone)
        kf_ok = all(p[0x13] == 0x4a for p in parts)
        layers = self.merge_layers(tone, m, takes)
        for l in layers:
            l['zones'] = self.merge_zones(tone, m, takes, l, kf_ok)
        before = sum(len(l['zones']) for l in tone['layers'])
        after = sum(len(l['zones']) for l in layers)
        vel = dict(tone.get('velocity') or {})
        if vel:
            vel['starts'] = [l['lo'] for l in layers[1:]]
        return {'name': tone['name'], 'layers': layers, 'velocity': vel, 'takes': [before, after],
                'lfo': self.lfo_limit(m) < self.a.max_shift, 'keyfollow100': kf_ok}


def run_tone(args):
    t, a = args
    mg = Merger(a)
    try:
        r = mg.tone(t, json.load(open(D.MAP)))
    except Exception as e:                              # noqa: BLE001 - one tone must not stop the run
        return t, None, mg, f'{type(e).__name__}: {e}'
    return t, r, mg, None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root', help='sampled tones (each directory with tone.json and its takes)')
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('--only', action='append', help='tone ids (glob, repeatable)')
    ap.add_argument('--level-db', type=float, default=1.5, help='level error a merge may leave (dB, 90th percentile)')
    ap.add_argument('--pitch-st', type=float, default=0.1, help='pitch envelope error (semitones)')
    ap.add_argument('--shape-db', type=float, default=2.0, help='spectral shape error (1/3 octave, dB)')
    ap.add_argument('--max-shift', type=int, default=12, help='largest transposition of a take (semitones)')
    ap.add_argument('--lfo-shift', type=int, default=2, help='largest transposition when the tone has an LFO')
    ap.add_argument('-j', '--jobs', type=int, default=4, help='tones in parallel (leave cores to a running capture)')
    a = ap.parse_args()
    tones = [json.load(open(p)) | {'_dir': os.path.dirname(p)}
             for p in sorted(glob.glob(os.path.join(a.root, '**', 'tone.json'), recursive=True))]
    tones = [t for t in tones if not t.get('drum') and (not a.only or any(fnmatch.fnmatch(t['id'], x) for x in a.only))]
    out, stats, disagree = {}, None, []
    if os.path.exists(a.output):
        out = json.load(open(a.output)).get('tones', {})
    tb = ta = 0
    with Pool(a.jobs) as pool:
        for t, r, mg, err in pool.imap(run_tone, [(t, a) for t in tones]):
            stats = {k: (stats or {}).get(k, 0) + v for k, v in mg.stats.items()}
            disagree += mg.disagree
            if r is None:
                print(f"{t['id']} {t['name']}: {err or 'not in the ROM map'}, kept as recorded", flush=True)
                continue
            out[t['id']] = r
            tb, ta = tb + r['takes'][0], ta + r['takes'][1]
            print(f"{t['id']} {t['name']:14s} takes {r['takes'][0]:4d} -> {r['takes'][1]:4d}  layers "
                  f"{len(t['layers'])} -> {len(r['layers'])}{'  (LFO)' if r['lfo'] else ''}"
                  f"{'' if r['keyfollow100'] else '  (pitch keyfollow, zones kept)'}", flush=True)
    json.dump({'tolerances': {k: v for k, v in vars(a).items() if k not in ('root', 'output', 'only', 'jobs')},
               'agreement': stats, 'disagreements': disagree, 'tones': out},
              open(a.output, 'w'), indent=1)
    if tb:
        print(f'takes {tb} -> {ta} ({ta / tb:.0%}); ROM vs recordings: {stats}')


if __name__ == '__main__':
    main()
