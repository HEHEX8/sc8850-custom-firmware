#!/usr/bin/env python3
"""Builds a SoundFont 2.04 (24-bit, sm24) from tones sampled by
`I2SCapture --sample-tones` in auto mode (each tone directory holds tone.json).

    local/venv/bin/python tools/sf2/make_sf2.py local/samples/auto -o local/SC-8850.sf2 [--name "SC-8850"]

Per note:
- the module's DC offset is removed and the sample starts at the note's onset
- melodic notes loop inside the held part: the loop start is where the waveform
  best continues the loop end (cross-correlation, both channels). Tones that decay
  while held get the loop's level evened out and the measured decay continued by the
  volume envelope; the sample ends shortly after the loop
- the release after note-off is measured (dB/s) and becomes the release time
- levels: the take's velocity is baked into it, so each sample is raised by what the
  SoundFont's standard velocity curve (40·log10(127/v) dB) takes off again, then one
  gain for the whole bank keeps the loudest sample below full scale. Relative levels
  between tones stay as on the module; initialAttenuation stays 0 (synths disagree on it)
- stereo takes become linked left/right samples; identical channels one mono sample
- drum kits go to bank 128, one-shot, with the GS exclusive groups (hi-hats etc.)
"""
import argparse
import glob
import fnmatch
import json
import os
import shutil
import struct
import sys
import tempfile

import numpy as np
from math import gcd
from scipy.signal import firwin, resample, resample_poly

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sample_analysis import load  # noqa: E402

TAIL_ZEROS = 46
EXCLUSIVE = {42: 1, 44: 1, 46: 1, 71: 2, 72: 2, 73: 3, 74: 3, 78: 4, 79: 4, 80: 5, 81: 5, 86: 6, 87: 6}

# generator numbers
G_PAN, G_ATTACK, G_HOLD, G_DECAY, G_SUSTAIN, G_RELEASE = 17, 34, 35, 36, 37, 38
G_FC, G_Q = 8, 9
G_INSTRUMENT, G_KEYRANGE, G_VELRANGE, G_SAMPLEID, G_MODES, G_EXCL, G_ROOT = 41, 43, 44, 53, 54, 57, 58


def timecents(seconds):
    return int(round(1200 * np.log2(max(seconds, 0.001))))


def db_curve(x, sr, win=0.02):
    """Level (dB) per `win` block of the louder channel."""
    n = int(sr * win)
    m = len(x) // n
    if m == 0:
        return np.array([-200.0])
    blocks = np.abs(x[:m * n]).max(axis=1).reshape(m, n)
    rms = np.sqrt((blocks ** 2).mean(axis=1))
    return 20 * np.log10(rms + 1e-12)


def slope_db_per_s(db, win, lo_drop=3, hi_drop=40):
    """Decay rate from a level curve: fit between lo_drop and hi_drop dB below its start."""
    if len(db) < 3:
        return None
    start = db[0]
    idx = np.where((db < start - lo_drop) & (db > start - hi_drop))[0]
    if len(idx) < 3:
        # decays faster than a block or not at all
        below = np.where(db < start - hi_drop)[0]
        return hi_drop / (win * max(below[0], 1)) if len(below) else None
    t = idx * win
    k = np.polyfit(t, db[idx], 1)[0]
    return -k if k < 0 else None


def find_loop(x, sr, lo, hi, min_len=0.12, win=384):
    """Loop [start, end) inside frames lo..hi: end near hi, start where the waveform before
    it best matches the waveform before end. Returns (start, end, score)."""
    end = min(hi, len(x))
    lo = max(lo, win)
    if end - win <= lo:
        return None
    max_len = end - lo
    min_len = int(sr * min_len)
    if max_len <= min_len + win:
        return None
    ref = x[end - win:end]                                   # win × ch
    best = (-2.0, None)
    # correlate the reference window with every candidate window (both channels summed)
    region = x[end - max_len - win:end - min_len]
    num = np.zeros(len(region) - win + 1)
    for c in range(x.shape[1]):
        num += np.correlate(region[:, c], ref[:, c], mode='valid')
    e = np.cumsum(np.concatenate([[0], (region ** 2).sum(axis=1)]))
    energy = e[win:] - e[:-win]
    er = (ref ** 2).sum()
    score = num / np.sqrt(np.maximum(energy * er, 1e-30))
    # prefer long loops a little: they keep vibrato and chorus movement
    length = (end - (end - max_len + np.arange(len(score)))).astype(float)
    weighted = score + 0.002 * (length / sr)
    i = int(np.argmax(weighted))
    start = end - max_len + i
    return start, end, float(score[i])


def fit_amount(groups):
    """Amount (cB) for the velocity-to-attenuation modulator that matches the module's own
    velocity curve: the SoundFont curve is (amount/960)·40·log10(127/v) dB, fitted to how
    the probe notes' level falls inside each velocity layer (pure level changes there).
    When no layer holds two probe notes (layers as narrow as the probe spacing), it is fitted
    to the fall from the loudest probe over the whole sweep instead: the default 960 would take
    off far more than a module that answers velocity gently (e.g. 36 dB at v16 where the module
    loses 18), and the recorded low layers would then be raised by that much.
    groups: (sweep [[velocity, peak dB]...], layer starts) pairs."""
    num = den = 0.0
    wnum = wden = 0.0          # whole-sweep fallback
    for sweep, starts in groups:
        bounds = [1] + list(starts) + [128]
        for lo, nxt in zip(bounds, bounds[1:]):
            pts = [(v, db) for v, db in sweep if lo <= v < nxt and db > -150]
            if len(pts) < 2:
                continue
            top_v, top_db = max(pts)
            for v, db in pts:
                if v == top_v:
                    continue
                m = 40 * np.log10(top_v / v)
                num += (top_db - db) * m
                den += m * m
        pts = [(v, db) for v, db in sweep if db > -150]
        if len(pts) >= 2:
            top_v, top_db = max(pts)
            for v, db in pts:
                if v < top_v:
                    m = 40 * np.log10(top_v / v)
                    wnum += (top_db - db) * m
                    wden += m * m
    if den == 0:
        if wden == 0:
            return 960
        num, den = wnum, wden
    return int(np.clip(round(960 * num / den), 240, 1440))


def velocity_amount(t):
    """Per tone (melodic); drum kits get one per key, see key_amount."""
    return fit_amount([(t['velocity']['sweep'], t['velocity']['starts'])] if t.get('velocity') else [])


def key_amount(k):
    """A drum key's own curve: an instrument keeps it in every kit that shares it."""
    return fit_amount([(k['sweep'], k['starts'])] if k.get('determined', True) and k.get('sweep') else [])


def prepare_note(path, sr, hold, velocity, drum):
    x = load(path)
    peak = np.abs(x).max()
    if peak <= 0:
        return None
    onset = int(np.argmax(np.abs(x).max(axis=1) > peak * 1e-3))
    start = max(0, onset - 8)
    x = x[start:]
    off = onset - start + int(hold * sr)                    # note-off, frames into x
    win = 0.02
    info = {'peak': peak}
    if drum:
        db = db_curve(x, sr, win)
        above = np.where(db > db.max() - 90)[0]
        end = min(len(x), (above[-1] + 1) * int(sr * win) if len(above) else len(x))
        info.update(data=x[:end], loop=None)
        return info

    db = db_curve(x, sr, win)
    # release: level curve from note-off
    rel_rate = slope_db_per_s(db[int(off / (sr * win)):], win)
    info['release'] = 96 / rel_rate if rel_rate else 0.05
    # Where to loop: once the held sound has settled (level within 1.5 dB of where it ends up,
    # 200 ms smoothed), plus room for a long loop. Samples then stay short: most tones settle
    # within a second or two, far before the take's note-off.
    last = int((off - 0.05 * sr) / (sr * win))
    smooth = np.convolve(db, np.ones(10) / 10, mode='same')
    held_db = np.median(smooth[max(0, last - 25):last])
    # decay while held: slope over the last second before note-off
    tail = db[max(0, last - 50):last]
    rate = max(0.0, -np.polyfit(np.arange(len(tail)) * win, tail, 1)[0]) if len(tail) > 5 else 0.0
    if rate > 0.5:
        settle = 2.0 * sr                                  # decaying: the attack's own shape first
    else:
        away = np.where(np.abs(smooth[:last] - held_db) > 1.5)[0]
        settle = ((away[-1] + 1) * win if len(away) else 0.2) * sr
    hi = int(min(off - 0.05 * sr, max(1.0 * sr, settle + 0.8 * sr)))
    lo = int(max(0.1 * sr, min(settle, hi - 0.4 * sr), hi - 1.2 * sr))
    if rate > 0.5:
        # the decay just before the loop, which the envelope continues
        seg = db[max(0, int(hi / (sr * win)) - 50):int(hi / (sr * win))]
        rate = max(0.0, -np.polyfit(np.arange(len(seg)) * win, seg, 1)[0]) if len(seg) > 5 else rate
    info['decay_rate'] = rate
    end_db = db[min(len(db) - 1, int(hi / (sr * win)))]
    loop = None
    if hi > 0.3 * sr and hi < len(x) - 64 and end_db > db.max() - 60:
        loop = find_loop(x, sr, lo, hi)
    if loop is None:
        # died away while held (or too short to loop): a one-shot up to where it falls silent
        above = np.where(db > db.max() - 90)[0]
        end = min(len(x), (above[-1] + 1) * int(sr * win) if len(above) else len(x))
        info.update(data=x[:end], loop=None)
        return info
    ls, le, score = loop
    data = x[:le + 64].copy()
    if rate > 0.5:
        # the held note decays: flatten the loop so it wraps without a level step
        t = np.arange(le - ls) / sr
        data[ls:le] *= (10 ** (rate * t / 20))[:, None]
    if score < 0.995:
        # imperfect match (noise, chorus-like movement): crossfade the loop's end into what
        # precedes its start, so the jump back lands on continuous material
        f = min(int(0.05 * sr), (le - ls) // 4, ls)
        w = np.arange(f) / f
        if score < 0.5:
            fo, fi = np.cos(w * np.pi / 2), np.sin(w * np.pi / 2)    # uncorrelated: equal power
        else:
            fo, fi = 1 - w, w
        data[le - f:le] = data[le - f:le] * fo[:, None] + data[ls - f:ls] * fi[:, None]
    data[le:] = data[ls:ls + len(data) - le]               # what interpolators read past the end
    info.update(data=data, loop=(ls, le), loop_score=score, loop_time=ls / sr)
    return info


def filter_mods(f):
    """A layer whose timbre follows velocity through a filter (tools/sampling/make_plan.py): the cutoff
    starts open at the layer's loudest velocity and closes by `amount` cents along the curve as
    velocity falls. Returns (generators, modulators)."""
    if not f:
        return [], []
    top = f.get('fromVelocity', 127)
    amount = int(np.clip(round(f['amount'] * 127 / top), -12000, 0))   # the modulator runs from 127, not the layer's top
    kind = {'linear': 0, 'concave': 1, 'convex': 2}[f['curve']]
    q = f.get('q', 0.707)
    peak = q / np.sqrt(1 - 1 / (4 * q * q)) if q > 0.7072 else 1.0      # resonance peak of a 2-pole low-pass
    src = 0x0002 | 0x0100 | kind << 10                                   # note-on velocity, negative, unipolar
    return [(G_FC, 13500), (G_Q, int(round(200 * np.log10(peak))))], [struct.pack('<HHhHH', src, G_FC, amount, 0, 0)]


def add_zones(inst_zones, t, z, p, zone_samples):
    """The instrument zones (one per channel) playing a prepared note. Each zone carries its
    velocity curve's amount (drum keys have their own) and, where planned, a velocity filter."""
    fgens, fmods = filter_mods(z.get('filter'))
    for sid, pan in zone_samples:
        gens = [(G_KEYRANGE, z['key_lo'] | z['key_hi'] << 8), (G_VELRANGE, z['vel_lo'] | z['vel_hi'] << 8)]
        if pan:
            gens.append((G_PAN, pan))
        if t['drum']:
            gens += [(G_RELEASE, timecents(p['frames'] / t['sampleRate'] + 0.5)), (G_MODES, 0)]
            if z['root'] in EXCLUSIVE:
                gens.append((G_EXCL, EXCLUSIVE[z['root']]))
        else:
            gens.append((G_RELEASE, timecents(min(p['release'], 20))))
            if p['loop']:
                gens.append((G_MODES, 1))
                if p['decay_rate'] > 0.5:
                    # sample's own decay until the loop, then the envelope continues it
                    gens += [(G_HOLD, timecents(p['loop_time'])), (G_DECAY, timecents(96 / p['decay_rate'])),
                             (G_SUSTAIN, 960)]
        gens += fgens + [(G_ROOT, z['root']), (G_SAMPLEID, sid)]
        inst_zones.setdefault(t['id'], []).append((gens, z['amount'], fmods))


def to_rate(d, loop, sr, rate):
    """Resamples a note to `rate` (polyphase). A loop keeps an exact whole-sample length: its
    body is resampled as one period (FFT), so it still wraps seamlessly."""
    g = gcd(rate, sr)
    up, down = rate // g, sr // g
    # flat to 99.7% of the lower Nyquist: the default filter already falls 2 dB by 15 kHz
    # (at 32 -> 48 kHz), right where cymbals and hi-hats live
    h = firwin(480 * max(up, down) + 1, min(sr, rate) / 2 * 0.997, fs=sr * up, window=('kaiser', 10))
    full = resample_poly(d, up, down, axis=0, window=h)
    if not loop:
        return full, None
    ls, le = loop
    ls2, n2 = round(ls * up / down), round((le - ls) * up / down)
    body = resample(d[ls:le], n2, axis=0)
    out = np.concatenate([full[:ls2], body, body[:64]])
    return out, (ls2, ls2 + n2)


class SampleStore:
    """Sample data streamed to temporary files (smpl: upper 16 bits, sm24: lower 8) with its
    headers, so a bank of any size is written without holding its samples in memory."""

    def __init__(self, tmpdir):
        self.smpl = open(os.path.join(tmpdir, 'smpl'), 'w+b')
        self.sm24 = open(os.path.join(tmpdir, 'sm24'), 'w+b')
        self.headers = []
        self.pos = 0

    def add(self, name, data, sr, root, loop, link, kind):
        v = np.clip(np.round(data * (1 << 23)), -(1 << 23), (1 << 23) - 1).astype(np.int32)
        v = np.concatenate([v, np.zeros(TAIL_ZEROS, np.int32)])
        self.smpl.write((v >> 8).astype('<i2').tobytes())
        self.sm24.write((v & 0xFF).astype(np.uint8).tobytes())
        n = len(data)
        ls, le = loop if loop else (max(0, n - 9), n - 1)
        p = self.pos
        self.headers.append(name20(name) + struct.pack('<IIIIIBbHH', p, p + n, p + ls, p + le, sr, root, 0, link, kind))
        self.pos += len(v)
        return len(self.headers) - 1

    def __len__(self):
        return len(self.headers)


def build(root, out, bank_name, rate=None, only=None, gain_db=None, merge=None):
    tones = [json.load(open(p)) | {'_dir': os.path.dirname(p)} for p in sorted(glob.glob(os.path.join(root, '**', 'tone.json'), recursive=True))]
    if merge:
        # zones and velocity layers tools/sf2/zone_merge.py found the module plays the same
        merged = json.load(open(merge))['tones']
        for t in tones:
            m = merged.get(t['id'])
            if m:
                t['layers'] = m['layers']
                if m.get('velocity'):
                    t['velocity'] = m['velocity']
    by_id = {t['id']: t for t in tones}      # every tone, for keys referring to another kit's
    if only:
        tones = [t for t in tones if any(fnmatch.fnmatch(t['id'], pat) for pat in only)]
    if not tones:
        sys.exit('no tone.json under ' + root + (f' matching {only}' if only else ''))
    tmp = tempfile.mkdtemp(prefix='make_sf2_', dir=os.path.dirname(os.path.abspath(out)))
    try:
        _build(tones, out, bank_name, rate, tmp, by_id, gain_db)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _build(tones, out, bank_name, rate, tmp, by_id, gain_db=None):
    # pass 1: prepare every note once, keep its data on disk and the rest in memory
    notes = []     # (tone, zone dict, prepared note without 'data')
    prepared = {}  # file -> prepared note (drum keys shared between kits)

    def prep(path, sr, hold, velocity, drum):
        if path not in prepared:
            p = prepare_note(path, sr, hold, velocity, drum)
            if p:
                p['npy'] = os.path.join(tmp, f'{len(prepared)}.npy')
                np.save(p['npy'], p['data'])
                p['absmax'] = float(np.abs(p['data']).max())
                p['frames'] = len(p['data'])
                del p['data']
            prepared[path] = p
        return prepared[path]

    for t in tones:
        sr = t['sampleRate']
        if t['drum']:
            root_dir = t['_dir'][:-len(t['id'])]
            for k in t['keys']:
                src_dir = t['_dir']
                seen = set()
                while 'sameAs' in k and 'notes' not in k and k['sameAs'] not in seen:
                    # the same sound as another kit's key (planned mode): its recording and curve
                    seen.add(k['sameAs'])
                    sid, skey = k['sameAs'].rsplit('#', 1)
                    src = by_id.get(sid)
                    if src is None:
                        break
                    ks = [x for x in src['keys'] if x['key'] == int(skey)]
                    if not ks:
                        break
                    k = ks[0] | {'key': k['key']}
                    src_dir = src['_dir']
                if 'notes' not in k:
                    print(f"  {t['id']} key {k['key']}: {k.get('sameAs')} not found, skipped")
                    continue
                amount = key_amount(k)
                for n in k['notes']:
                    # notes of a key another kit already had point into that kit ("path")
                    path = os.path.normpath(os.path.join(root_dir, n['path']) if 'path' in n else os.path.join(src_dir, n['file']))
                    p = prep(path, sr, n.get('hold', t['hold']), n['velocity'], True)
                    if p:
                        notes.append((t, {'key_lo': k['key'], 'key_hi': k['key'], 'root': k['key'],
                                          'vel_lo': n['lo'], 'vel_hi': n['hi'], 'velocity': n['velocity'],
                                          'amount': amount, 'path': path, 'filter': n.get('filter')}, p))
        else:
            for layer in t['layers']:
                zs = layer['zones']
                for i, z in enumerate(zs):
                    path = os.path.join(t['_dir'], z['file'])
                    # planned takes held adaptively record their own hold
                    p = prep(path, sr, z.get('hold', t['hold']), layer['velocity'], False)
                    if p:
                        notes.append((t, {'key_lo': 0 if i == 0 else z['lo'], 'key_hi': 127 if i == len(zs) - 1 else z['hi'],
                                          'root': z['root'], 'vel_lo': layer['lo'], 'vel_hi': layer['hi'],
                                          'velocity': layer['velocity'], 'path': path, 'filter': layer.get('filter')}, p))
        print(f"{t['id']} {t['name']}: prepared", flush=True)

    # one gain for the bank: velocity compensation, then the loudest sample at -0.5 dBFS
    amounts = {t['id']: velocity_amount(t) for t in tones if not t['drum']}
    for t, z, p in notes:
        z.setdefault('amount', amounts.get(t['id'], 960))
        z['comp'] = 10 ** (z['amount'] / 960 * 40 * np.log10(127 / z['velocity']) / 20)
    loudest = max(p['absmax'] * z['comp'] for _, z, p in notes)
    if gain_db is None:
        gain = 10 ** (-0.5 / 20) / loudest
    else:
        # a fixed gain keeps the module's own levels across banks built separately. A note whose
        # velocity compensation would push it past -0.5 dBFS (a very low layer of a tone that
        # answers velocity steeply, e.g. a 1-6 layer) is raised only that far: at those velocities
        # it then plays that much quieter than the module
        gain = 10 ** (gain_db / 20)
        limit = 10 ** (-0.5 / 20)
        capped = []
        for t, z, p in notes:
            if p['absmax'] * z['comp'] * gain > limit:
                over = 20 * np.log10(p['absmax'] * z['comp'] * gain / limit)
                z['comp'] = limit / (p['absmax'] * gain)
                capped.append(f"{t['name']} k{z['root']} v{z['velocity']} (-{over:.1f} dB)")
        if capped:
            print(f'{len(capped)} notes limited to -0.5 dBFS: ' + ', '.join(capped[:12]) + (' ...' if len(capped) > 12 else ''))
        loudest = max(p['absmax'] * z['comp'] for _, z, p in notes)
    print(f'bank gain {20 * np.log10(gain):+.1f} dB (loudest sample {20 * np.log10(loudest * gain):+.1f} dBFS)')

    # pass 2: level, rate and write, one note at a time
    store, inst_zones = SampleStore(tmp), {}
    shared = {}    # (file, velocity compensation) -> the zone's samples, written once
    for t, z, p in notes:
        skey = (z['path'], round(z['comp'], 9))
        if skey in shared:
            add_zones(inst_zones, t, z, p, shared[skey])
            continue
        d = np.load(p['npy']) * z['comp'] * gain
        loop, sr = p['loop'], t['sampleRate']
        if rate and rate != sr:
            d, loop = to_rate(d, loop, sr, rate)
            sr = rate
        base = f"{t['name'][:11]} {z['root']}v{z['velocity']}"
        if not np.allclose(d[:, 0], d[:, 1], atol=2 ** -20):
            li = len(store)
            store.add(base + 'L', d[:, 0], sr, z['root'], loop, li + 1, 4)
            store.add(base + 'R', d[:, 1], sr, z['root'], loop, li, 2)
            zone_samples = [(li, -500), (li + 1, 500)]
        else:
            zone_samples = [(store.add(base, d[:, 0], sr, z['root'], loop, 0, 1), 0)]
        shared[skey] = zone_samples
        add_zones(inst_zones, t, z, p, zone_samples)

    if amounts:
        print('velocity curves (cB, SoundFont default 960):', {t['name']: amounts[t['id']] for t in tones if not t['drum']})
    kits = [t for t in tones if t['drum']]
    if kits:
        reused = sum(1 for t in kits for k in t['keys'] if 'sameAs' in k)
        print(f"drums: {len(kits)} kits, {sum(len(t['keys']) for t in kits)} keys, {reused} shared with an earlier kit")
    write_sf2(out, bank_name, tones, inst_zones, store)
    loops = [p for p in prepared.values() if p and p.get('loop')]
    if loops:
        sc = np.array([p['loop_score'] for p in loops])
        print(f'{len(store)} samples, {len(loops)} loops (match median {np.median(sc):.4f}, worst {sc.min():.4f})')
    print(f'wrote {out} ({os.path.getsize(out) / 1e6:.1f} MB)')


def chunk(cid, data):
    pad = b'\0' if len(data) % 2 else b''
    return cid + struct.pack('<I', len(data)) + data + pad


def lst(ltype, *chunks):
    body = ltype + b''.join(chunks)
    return b'LIST' + struct.pack('<I', len(body)) + body


def zstr(s):
    """INFO strings: zero terminated, padded to an even size (the size counts the padding)."""
    b = s.encode('ascii', 'replace') + b'\0'
    return b + b'\0' * (len(b) % 2)


def name20(s):
    return s.encode('ascii', 'replace')[:19].ljust(20, b'\0')


def write_sf2(path, bank_name, tones, inst_zones, store):
    headers = store.headers + [name20('EOS') + bytes(26)]

    # Global zone per instrument, modulators only (one with the same sources, destination and
    # transform replaces a default one):
    # - velocity to filter cutoff: darkens soft notes, but the takes already carry the module's
    #   brightness, so amount 0 (the SF2.01 form and the one FluidSynth uses)
    # Each zone then replaces velocity to attenuation with the module's own curve (fit_amount).
    vel2fc = [struct.pack('<HHhHH', 0x0102, 8, 0, 0x0000, 0), struct.pack('<HHhHH', 0x0102, 8, 0, 0x0C02, 0)]
    inst, ibag, igen, imod = [], [], [], []
    phdr, pbag, pgen = [], [], []
    order = [t for t in tones if t['id'] in inst_zones]
    for i, t in enumerate(order):
        inst.append(name20(t['name']) + struct.pack('<H', len(ibag)))
        ibag.append(struct.pack('<HH', len(igen), len(imod)))      # global zone: modulators only
        imod += vel2fc
        for gens, amount, fmods in inst_zones[t['id']]:
            ibag.append(struct.pack('<HH', len(igen), len(imod)))
            imod.append(struct.pack('<HHhHH', 0x0502, 48, amount, 0, 0))
            imod += fmods
            igen += [struct.pack('<Hh', g, a) for g, a in gens]
        bank = 128 if t['drum'] else t['msb']
        phdr.append(name20(t['name']) + struct.pack('<HHHIII', t['program'], bank, len(pbag), 0, 0, 0))
        pbag.append(struct.pack('<HH', len(pgen), 0))
        pgen.append(struct.pack('<HH', G_INSTRUMENT, i))
    if len(igen) >= 1 << 16 or len(ibag) >= 1 << 16 or len(imod) >= 1 << 16:
        sys.exit(f'{len(igen)} generators / {len(ibag)} zones: over the 65535 a SoundFont can index; '
                 'split the bank with --only (for example by program ranges)')
    inst.append(name20('EOI') + struct.pack('<H', len(ibag)))
    ibag.append(struct.pack('<HH', len(igen), len(imod)))
    igen.append(bytes(4))
    phdr.append(name20('EOP') + struct.pack('<HHHIII', 0, 0, len(pbag), 0, 0, 0))
    pbag.append(struct.pack('<HH', len(pgen), 0))
    pgen.append(bytes(4))
    mod_end = bytes(10)

    info = lst(b'INFO', chunk(b'ifil', struct.pack('<HH', 2, 4)), chunk(b'isng', zstr('EMU8000')),
               chunk(b'INAM', zstr(bank_name)),
               chunk(b'ICMT', zstr("Sampled from the module's digital output by SMF Capture Studio. Personal use.")))
    pdta = lst(b'pdta', chunk(b'phdr', b''.join(phdr)), chunk(b'pbag', b''.join(pbag)), chunk(b'pmod', mod_end),
               chunk(b'pgen', b''.join(pgen)), chunk(b'inst', b''.join(inst)), chunk(b'ibag', b''.join(ibag)),
               chunk(b'imod', b''.join(imod) + mod_end), chunk(b'igen', b''.join(igen)), chunk(b'shdr', b''.join(headers)))
    # sdta streamed from the store's files. An odd number of sample points gets one more (silent)
    # point: sm24 then has an even size with no pad byte, which every reader accepts (BASS, used by
    # VirtualMIDISynth, rejects an odd-sized sm24 with BASS_ERROR_FILEFORM)
    if store.sm24.tell() % 2:
        store.smpl.write(b'\0\0')
        store.sm24.write(b'\0')
    n_smpl, n_sm24 = store.smpl.tell(), store.sm24.tell()
    pad24 = n_sm24 % 2
    sdta_size = 4 + 8 + n_smpl + 8 + n_sm24 + pad24
    if 4 + len(info) + 8 + sdta_size + len(pdta) >= 1 << 32:
        sys.exit(f'{(n_smpl + n_sm24) / 1e9:.1f} GB of samples: over the 4 GB a RIFF file can hold; '
                 'split the bank with --only')
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 4 + len(info) + 8 + sdta_size + len(pdta)) + b'sfbk' + info)
        f.write(b'LIST' + struct.pack('<I', sdta_size) + b'sdta')
        for cid, src, n in ((b'smpl', store.smpl, n_smpl), (b'sm24', store.sm24, n_sm24)):
            f.write(cid + struct.pack('<I', n))
            src.flush()
            src.seek(0)
            shutil.copyfileobj(src, f, 1 << 24)
        if pad24:
            f.write(b'\0')
        f.write(pdta)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('--name', default='SC-8850')
    ap.add_argument('--gain-db', type=float, help='one fixed gain instead of normalizing this bank: use the same for '
                                                    'banks built in parts so their levels stay the module\'s')
    ap.add_argument('--only', action='append', help='tone ids to include (glob, repeatable), e.g. "8850Map/drum-*"')
    ap.add_argument('--rate', type=int, help='store samples at this rate (e.g. 48000: synths running at 44.1/48 kHz '
                                               'then keep the top octave the module has; 32 kHz takes lose 3-5 dB above 12 kHz)')
    ap.add_argument('--merge', help='tools/sf2/zone_merge.py output: leave out the takes it found redundant')
    a = ap.parse_args()
    build(a.root, a.output, a.name, a.rate, a.only, a.gain_db, a.merge)


if __name__ == '__main__':
    main()
