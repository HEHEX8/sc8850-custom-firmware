#!/usr/bin/env python3
"""Scores ROM-built SoundFonts (tools/sf2/make_rom_sf2.py) against takes of the module, tone by tone.

Every planned note of a take directory (<root>/<id>/tone.json + kKKK_vVVV.wav, the layout of the
sampler's planned mode and of tools/sampling/emu_sample.py; per-take hold in kKKK_vVVV.json) is played by
FluidSynth with the take's key, velocity and hold (32 kHz float, or --rate resampled to 32 kHz; reverb
and chorus off, volume and expression 127, drum kits on channel 10 = bank 128), one MIDI file per
tone, and compared with the take. Both signals are aligned on their own onset (first sample above
-80 dB of the peak; the takes and the render are exactly 0 before the note). Per note:

- level: energy of the first 0.5 s (of the hold if shorter, at least 0.1 s). Per tone the median
  render - take difference is the tone's offset; the global offset is the median over tones
  (FluidSynth gain against the capture level), so a tone's balance error is offset - global.
  Per note, what is left after the tone's offset.
- spectrum: 1/3-octave shape (as tools/sf2/zone_merge.py): RMS dB difference after removing its mean,
  over the bands within 30 dB of either peak, up to --fmax; attack 50-300 ms and body 0.3-1.5 s (the
  body ends where the take has fallen 40 dB). Tilt: slope of that difference (dB/octave, + = the
  SoundFont brighter).
- level curve (20 ms frames smoothed over 200 ms, the note's level offset removed): 90th percentile
  |difference| while held and in the release, over frames within 40 dB of the take's peak (either
  signal); the decay slope difference while held (dB/s, + = the SoundFont decays slower); the release
  time ratio (log2 of the time to fall 20 dB below the last 50 ms before note-off, 5 ms frames,
  SoundFont / take; rt = the take's time) and the attack time difference (ms to reach 3 dB below the
  first second's maximum).
- pitch: render against take in cents over the steady part (0.3-1.5 s, or what the note has),
  from the cross-correlation of their log-frequency spectra (partials emphasised), with the
  correlation as confidence (pitch is reported where it is >= --pitch-conf).
- sounds: whether the take and the render sound at all (peak above -120 dBFS).
- balance: left/right energy ratio difference (dB).

    local/venv/bin/python tools/sf2/rom_sf2_eval.py /root/romfix/base/SC-8850_ROM_*.sf2 \\
        --takes /root/emu_samples/planned_emu/8850Map -o /root/romfix/base/eval_emu.json -j 10
    # (all 1300 tones, 66k notes: about 6 minutes on 10 cores) a subset, and what changed against an
    # earlier run (whose global offset then judges the tone balance):
    local/venv/bin/python tools/sf2/rom_sf2_eval.py new_*.sf2 --takes ... --only '000-004-0*' \\
        -o new.json --baseline /root/romfix/base/eval_emu.json

Per-note fields in the JSON: key, vel, hold, ts/rs (take/render silent), takeDb, lvl (level after the
tone offset), sa/sb (shape attack/body), ta/tb (tilt), eh/er (level curve held/release), ds (decay
slope), rr/rt (release ratio, take release time), att (attack ms), pc/pq (pitch cents, confidence), bal.
The JSON has per tone: the SoundFont file used, offsets, medians of every metric, the mean band
difference vectors (attack and body, mean removed), a ranking score and every note's metrics;
plus a summary (medians over tones, worst tones per metric). Score (a ranking aid, in dB-like units):
|balance| + median |note level| + mean of the shape medians + held curve + release curve / 2 +
|pitch cents| / 10 + 30 x the fraction of notes the SoundFont gets silent or extra.
"""
import argparse
import fnmatch
import glob
import json
import os
import shutil
import struct
import subprocess
import tempfile
import time
import warnings
from multiprocessing import Pool

for _v in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ.setdefault(_v, '1')
import numpy as np
from scipy.signal import resample_poly

SR = 32000
SILENT = 1e-6                                   # -120 dBFS: a note that does not sound
FRAME = 0.02
F3 = 63 * 2 ** (np.arange(24) / 3)              # 1/3-octave centres, as tools/sf2/zone_merge.py
ATTACK, BODY = (0.05, 0.3), (0.3, 1.5)
TICKS = 960                                      # MIDI ticks per second (division 480 at 120 bpm)
# pitch: log-frequency grid (2 cents) the spectra are compared on
P_STEP = 2
P_LO, P_HI = 50.0, 8000.0
P_GRID = P_LO * 2 ** (np.arange(0, 1200 * np.log2(P_HI / P_LO), P_STEP) / 1200)
P_MAXLAG = 1300 // P_STEP                        # search +-13 semitones (catches coarse-tune errors)


# ---- files -----------------------------------------------------------------------------------
def sf2_presets(path):
    """[(bank, program, name)] of a SoundFont (reads the phdr chunk only)."""
    with open(path, 'rb') as f:
        head = f.read(12)
        if head[:4] != b'RIFF' or head[8:12] != b'sfbk':
            raise ValueError(f'{path}: not a SoundFont')
        end = 8 + struct.unpack('<I', head[4:8])[0]
        pos = 12
        while pos + 8 <= end:
            f.seek(pos)
            cid, n = struct.unpack('<4sI', f.read(8))
            if cid == b'LIST' and f.read(4) == b'pdta':
                sub, stop = pos + 12, pos + 8 + n
                while sub + 8 <= stop:
                    f.seek(sub)
                    sid, sn = struct.unpack('<4sI', f.read(8))
                    if sid == b'phdr':
                        d = f.read(sn)
                        out = []
                        for i in range(0, sn - 38, 38):            # the last record is EOP
                            prog, bank = struct.unpack('<HH', d[i + 20:i + 24])
                            out.append((bank, prog, d[i:i + 20].split(b'\0')[0].decode('latin-1')))
                        return out
                    sub += 8 + sn + (sn & 1)
            pos += 8 + n + (n & 1)
    return []


def read_wav(path):
    """(frames x 2 float64, sample rate) of a PCM (16/24/32-bit) or float WAV."""
    d = open(path, 'rb').read()
    pos, fmt, data = 12, None, None
    while pos + 8 <= len(d):
        cid, n = d[pos:pos + 4], struct.unpack('<I', d[pos + 4:pos + 8])[0]
        if cid == b'fmt ':
            tag, ch, sr, _, _, bits = struct.unpack('<HHIIHH', d[pos + 8:pos + 24])
            if tag == 0xFFFE:
                tag = struct.unpack('<H', d[pos + 32:pos + 34])[0]
            fmt = (tag, ch, sr, bits)
        elif cid == b'data':
            data = d[pos + 8:pos + 8 + n]
            break
        pos += 8 + n + (n & 1)
    tag, ch, sr, bits = fmt
    if tag == 3:
        x = np.frombuffer(data, '<f4' if bits == 32 else '<f8').astype(np.float64)
    elif bits == 16:
        x = np.frombuffer(data, '<i2') / 32768.0
    elif bits == 24:
        b = np.frombuffer(data[:len(data) // 3 * 3], np.uint8).reshape(-1, 3).astype(np.int32)
        v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
        x = np.where(v >= 1 << 23, v - (1 << 24), v) / float(1 << 23)
    else:
        x = np.frombuffer(data, '<i4') / 2.0 ** 31
    x = x[:len(x) // ch * ch].reshape(-1, ch)
    if ch == 1:
        x = np.repeat(x, 2, axis=1)
    return x[:, :2], sr


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def write_midi(path, notes, msb, program, drum, starts, slots):
    """One tone's notes one after another; each slot ends with All Sound Off, so a SoundFont release
    longer than the take's cannot reach the next note."""
    ch = 9 if drum else 0
    ev = [] if drum else [(0, bytes([0xB0 | ch, 0, msb])), (0, bytes([0xB0 | ch, 32, 0]))]
    ev += [(0, bytes([0xC0 | ch, program])), (0, bytes([0xB0 | ch, 7, 127])), (0, bytes([0xB0 | ch, 11, 127])),
           (0, bytes([0xB0 | ch, 10, 64])), (0, bytes([0xB0 | ch, 91, 0])), (0, bytes([0xB0 | ch, 93, 0]))]
    for n, t0, slot in zip(notes, starts, slots):
        on = int(round(t0 * TICKS))
        ev.append((on, bytes([0x90 | ch, n['key'], n['velocity']])))
        ev.append((on + max(int(round(n['hold'] * TICKS)), 1), bytes([0x80 | ch, n['key'], 0])))
        ev.append((int(round((t0 + slot - 0.02) * TICKS)), bytes([0xB0 | ch, 120, 0])))
    ev.sort(key=lambda e: e[0])
    body, last = b'', 0
    for tick, msg in ev:
        body += vlq(tick - last) + msg
        last = tick
    body += vlq(TICKS // 2) + b'\xff\x2f\x00'
    with open(path, 'wb') as f:
        f.write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, TICKS // 2))
        f.write(b'MTrk' + struct.pack('>I', len(body)) + body)


# ---- tones and their notes -------------------------------------------------------------------
def load_tone(path):
    """The tone's planned notes [{key, velocity, hold, file}] from tone.json (per-take json wins)."""
    t = json.load(open(path))
    d = os.path.dirname(path)
    notes = []

    def add(key, vel, hold, f):
        p = os.path.join(d, f)
        if not os.path.exists(p):
            return
        side = p[:-4] + '.json'
        if os.path.exists(side):
            s = json.load(open(side))
            key, vel, hold = s.get('key', key), s.get('velocity', vel), s.get('hold', hold)
        notes.append({'key': int(key), 'velocity': int(vel), 'hold': float(hold), 'file': f})

    if t.get('drum'):
        for k in t.get('keys', []):
            for n in k.get('notes', []):
                add(k['key'], n['velocity'], n.get('hold', t.get('hold', 0.3)), n['file'])
    else:
        for layer in t.get('layers', []):
            for z in layer['zones']:
                add(z['root'], layer['velocity'], z.get('hold', t.get('hold', 2.0)), z['file'])
    notes.sort(key=lambda n: (n['velocity'], n['key']))
    return {'id': t['id'], 'name': t['name'], 'msb': t['msb'], 'lsb': t.get('lsb', 0), 'program': t['program'],
            'drum': bool(t.get('drum')), 'dir': d, 'notes': notes}


# ---- signal features -------------------------------------------------------------------------
def onset(x):
    a = np.abs(x).max(axis=1)
    pk = a.max() if len(a) else 0.0
    if pk < SILENT:
        return None
    return int(np.argmax(a > max(pk * 1e-4, 1e-7)))


def level_curve(x, frame=FRAME):
    n = int(SR * frame)
    m = len(x) // n
    e = (x[:m * n] ** 2).sum(axis=1).reshape(m, n).mean(axis=1)
    return 10 * np.log10(e + 1e-20)


def smooth_db(x, frames=10):
    """Level curve averaged over 200 ms in energy (as tools/sf2/zone_merge.py)."""
    e = 10 ** (np.asarray(x) / 10)
    k = min(frames, len(e))
    return 10 * np.log10(np.convolve(e, np.ones(k) / k, mode='same') + 1e-30)


def bands(seg):
    """1/3-octave band energies (dB) of a stereo segment."""
    if len(seg) < 256:
        return None
    spec = (np.abs(np.fft.rfft(seg * np.hanning(len(seg))[:, None], axis=0)) ** 2).sum(axis=1)
    f = np.fft.rfftfreq(len(seg), 1 / SR)
    idx = np.floor(3 * np.log2(np.maximum(f, 1e-9) / 63) + 0.5).astype(int)
    ok = (idx >= 0) & (idx < len(F3))
    e = np.zeros(len(F3))
    np.add.at(e, idx[ok], spec[ok])
    return 10 * np.log10(e + 1e-20)


def shape(ref, tgt, nb):
    """(RMS dB, tilt dB/octave, mean-removed difference with NaN where it does not count)."""
    r, t = ref[:nb], tgt[:nb]
    ok = (r > r.max() - 30) | (t > t.max() - 30)
    d = t - r
    d = d - d[ok].mean()
    rms = float(np.sqrt((d[ok] ** 2).mean()))
    oct_ = np.arange(nb) / 3
    tilt = float(np.polyfit(oct_[ok], d[ok], 1)[0]) if ok.sum() >= 3 else 0.0
    return rms, tilt, np.where(ok, d, np.nan)


def logspec(seg):
    """Log-frequency spectrum (P_GRID) of a mono segment with its partials emphasised: dB minus a
    1/3-octave moving average, floored at 0, nothing more than 60 dB below the peak."""
    n = len(seg)
    nfft = 1 << (int(np.ceil(np.log2(max(n, 4096)))) + 1)
    db = 20 * np.log10(np.abs(np.fft.rfft(seg * np.hanning(n), nfft)) + 1e-12)
    fb = np.arange(len(db)) * SR / nfft
    # each grid cell: its loudest bin where the cell holds bins, interpolated where it is narrower
    idx = np.searchsorted(fb, P_GRID * 2 ** (-P_STEP / 2400))
    nxt = np.r_[idx[1:], idx[-1]]
    s = np.interp(P_GRID, fb, db)
    wide = nxt > idx
    s[wide] = np.maximum.reduceat(db, idx)[wide]
    k = 400 // P_STEP
    base = np.convolve(s, np.ones(k) / k, mode='same')
    w = np.maximum(s - base, 0)
    w[s < s.max() - 60] = 0
    return w


def pitch_shift(a, b):
    """(cents b is above a, normalised correlation) from two logspec vectors."""
    na, nb_ = np.linalg.norm(a), np.linalg.norm(b)
    if na <= 0 or nb_ <= 0:
        return None, 0.0
    n = 1 << int(np.ceil(np.log2(len(a) + P_MAXLAG + 1)))
    r = np.fft.irfft(np.conj(np.fft.rfft(a, n)) * np.fft.rfft(b, n), n)
    vals = np.r_[r[n - P_MAXLAG:], r[:P_MAXLAG + 1]] / (na * nb_)      # lags -P_MAXLAG..P_MAXLAG
    i = int(np.argmax(vals))
    lag = float(i - P_MAXLAG)
    if 0 < i < len(vals) - 1:
        y0, y1, y2 = vals[i - 1:i + 2]
        den = y0 - 2 * y1 + y2
        if den < 0:
            lag += 0.5 * (y0 - y2) / den
    return lag * P_STEP, float(vals[i])


class Sig:
    """A note's signal from its onset, with the curves the comparison needs."""

    def __init__(self, x):
        on = onset(x)
        self.silent = on is None
        if self.silent:
            return
        self.x = x[on:]
        self.curve = level_curve(self.x)
        self.smooth = smooth_db(self.curve)

    def level(self, win):
        return float(10 * np.log10((self.x[:int(win * SR)] ** 2).sum(axis=1).mean() + 1e-20))

    def balance(self, win):
        s = self.x[:int(win * SR)]
        return float(10 * np.log10(((s[:, 0] ** 2).sum() + 1e-20) / ((s[:, 1] ** 2).sum() + 1e-20)))

    def attack_ms(self):
        c = level_curve(self.x[:SR], 0.005)
        if not len(c):
            return None
        return float(5 * (np.argmax(c >= c.max() - 3) + 0.5))

    def fall_time(self, start, db):
        """Seconds from `start` until the level (5 ms frames) is `db` below its mean over the 50 ms
        before `start`, interpolated between frames (None if it never gets there)."""
        if not hasattr(self, 'c5'):
            self.c5 = level_curve(self.x, 0.005)
        c = self.c5
        i0 = int(round(start / 0.005))
        if i0 >= len(c) or i0 < 10:
            return None
        ref = 10 * np.log10(np.mean(10 ** (c[i0 - 10:i0] / 10)))
        below = np.nonzero(c[i0:] < ref - db)[0]
        if not len(below):
            return None
        j = i0 + below[0]
        # linear interpolation of the crossing between frames j-1 and j (frame centres)
        a, b = c[j - 1], c[j]
        frac = (a - (ref - db)) / (a - b) if a > b else 1.0
        return max((j - 1 + frac + 0.5) * 0.005 - start, 0.0025)


def compare(take, rend, hold, nb):
    """Metrics of one note (render against take), both Sig."""
    out = {}
    lw = float(np.clip(hold, 0.1, 0.5))
    tl = take.level(lw)
    out['takeDb'] = round(tl, 2)
    out['diff'] = rend.level(lw) - tl
    out['bal'] = round(rend.balance(lw) - take.balance(lw), 2)
    ta, ra = take.attack_ms(), rend.attack_ms()
    out['att'] = round(ra - ta, 1) if ta is not None and ra is not None else None
    # spectrum
    tpk_i = int(np.argmax(take.smooth))
    tpk = take.smooth[tpk_i]
    after = np.nonzero(take.smooth[tpk_i:] < tpk - 40)[0]
    t40 = (tpk_i + after[0]) * FRAME if len(after) else len(take.smooth) * FRAME
    after30 = np.nonzero(take.smooth[tpk_i:] < tpk - 30)[0]
    t30 = (tpk_i + after30[0]) * FRAME if len(after30) else len(take.smooth) * FRAME
    diffs = {}
    for name, (a, b) in (('a', ATTACK), ('b', (BODY[0], min(BODY[1], t40)))):
        if b - a < 0.1 or len(take.x) < b * SR or len(rend.x) < b * SR:
            out['s' + name] = out['t' + name] = None
            continue
        bt, br = bands(take.x[int(a * SR):int(b * SR)]), bands(rend.x[int(a * SR):int(b * SR)])
        rms, tilt, d = shape(bt, br, nb)
        out['s' + name], out['t' + name] = round(rms, 2), round(tilt, 2)
        diffs[name] = d
    # level curve, the note's level offset removed
    T = take.smooth
    R = rend.smooth - out['diff']
    n = len(R)
    floor = tpk - 60
    T = np.maximum(np.r_[T, np.full(max(n - len(T), 0), floor)][:n], floor)
    R = np.maximum(R, floor)
    t = (np.arange(n) + 0.5) * FRAME
    d = R - T
    loud = np.maximum(T, R) > tpk - 40
    held = loud & (t >= 0.04) & (t < hold)
    rel = loud & (t >= hold)
    out['eh'] = round(float(np.percentile(np.abs(d[held]), 90)), 2) if held.sum() >= 3 else None
    out['er'] = round(float(np.percentile(np.abs(d[rel]), 90)), 2) if rel.sum() >= 3 else None
    sl = held & (t >= 0.1)
    out['ds'] = round(float(np.polyfit(t[sl], d[sl], 1)[0]), 2) if sl.sum() >= 15 else None
    # release: time to fall 20 dB after note-off
    rr = ft = None
    io = int(hold / FRAME)
    if io < len(take.curve) and take.curve[io] > tpk - 45:
        ft = take.fall_time(hold, 20)
        fr = rend.fall_time(hold, 20)
        if ft is not None:
            rr = np.log2((fr if fr is not None else len(rend.x) / SR - hold) / ft)
    out['rr'] = round(float(rr), 2) if rr is not None else None
    out['rt'] = round(ft, 3) if ft is not None else None
    # pitch over the steady part
    b = min(BODY[1], max(hold, t30))
    a = 0.3 if b >= 0.6 else 0.05
    out['pc'] = out['pq'] = None
    if b - a >= 0.1 and len(take.x) >= b * SR and len(rend.x) >= b * SR:
        st = take.x[int(a * SR):int(b * SR)].sum(axis=1)
        sr_ = rend.x[int(a * SR):int(b * SR)].sum(axis=1)
        cents, conf = pitch_shift(logspec(st), logspec(sr_))
        if cents is not None:
            out['pc'], out['pq'] = round(cents, 1), round(conf, 2)
    return out, diffs


# ---- one tone --------------------------------------------------------------------------------
def render(tone, sf2, tmp, gain, rate=SR):
    """Plays the tone's notes (FluidSynth at `rate`, brought to 32 kHz); returns (render, [(start s, slot s)], wav)."""
    notes = tone['notes']
    starts, slots, t = [], [], 0.5
    for n in notes:
        slot = max(n['length'], n['hold'] + 0.5) + 1.0
        starts.append(t)
        slots.append(slot)
        t += slot
    mid, wav = os.path.join(tmp, 'eval.mid'), os.path.join(tmp, 'eval.wav')
    bank = 128 if tone['drum'] else tone['msb']
    write_midi(mid, notes, bank, tone['program'], tone['drum'], starts, slots)
    subprocess.run(['fluidsynth', '-ni', '-q', '-g', str(gain), '-r', str(rate), '-R', '0', '-C', '0',
                    '-o', 'synth.dynamic-sample-loading=1', '-o', 'synth.polyphony=256',
                    '-O', 'float', '-T', 'wav', '-F', wav, sf2, mid], check=True, capture_output=True)
    x, sr = read_wav(wav)
    if sr != SR:
        g = np.gcd(int(sr), SR)
        x = resample_poly(x, SR // g, int(sr) // g, axis=0)
    return x, list(zip(starts, slots)), wav


def eval_tone(job):
    try:
        return _eval_tone(job)
    except Exception as e:                              # noqa: BLE001 - one tone must not stop the run
        tone = job[0]
        return tone['id'], {'name': tone['name'], 'msb': tone['msb'], 'lsb': tone['lsb'], 'program': tone['program'],
                            'drum': tone['drum'], 'error': f'{type(e).__name__}: {e}', 'notes': []}


def _eval_tone(job):
    tone, sf2, a = job
    t0 = time.time()
    res = {'name': tone['name'], 'msb': tone['msb'], 'lsb': tone['lsb'], 'program': tone['program'],
           'drum': tone['drum'], 'sf2': os.path.basename(sf2) if sf2 else None, 'notes': []}
    if not tone['notes']:
        res['error'] = 'no takes'
        return tone['id'], res
    nb = int(np.sum(F3 * 2 ** (1 / 6) <= a.fmax * 1.001)) or len(F3)
    takes = []
    for n in tone['notes']:
        x, sr = read_wav(os.path.join(tone['dir'], n['file']))
        if sr != SR:
            raise RuntimeError(f"{n['file']}: {sr} Hz")
        on = onset(x)
        n['length'] = (len(x) - (on or 0)) / SR
        takes.append(Sig(x))
    if sf2 is None:
        res['error'] = 'preset not in the SoundFonts'
        res['notes'] = [{'key': n['key'], 'vel': n['velocity'], 'hold': n['hold'], 'ts': ts.silent, 'rs': True}
                        for n, ts in zip(tone['notes'], takes)]
        return tone['id'], _summarise(res, a)
    tmp = tempfile.mkdtemp(dir=a.tmp)
    try:
        x, slots, wav = render(tone, sf2, tmp, a.gain, a.rate)
        if a.keep_renders:
            shutil.copy(wav, os.path.join(a.keep_renders, tone['id'].replace('/', '_') + '.wav'))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    bands_d = {'a': [], 'b': []}
    for n, take, (st, slot) in zip(tone['notes'], takes, slots):
        seg = x[max(int((st - 0.01) * SR), 0):int((st + slot - 0.03) * SR)]
        rend = Sig(seg)
        row = {'key': n['key'], 'vel': n['velocity'], 'hold': round(n['hold'], 3), 'ts': take.silent, 'rs': rend.silent}
        if not take.silent and not rend.silent:
            m, diffs = compare(take, rend, n['hold'], nb)
            row.update(m)
            for k, d in diffs.items():
                bands_d[k].append(d)
        res['notes'].append(row)
    for k, v in bands_d.items():
        if v:
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', RuntimeWarning)          # a band no note counts
                mean = np.nanmean(np.array(v), axis=0)
            res['bands_' + k] = [None if not np.isfinite(y) else round(float(y), 2) for y in mean]
    res['seconds'] = round(time.time() - t0, 1)
    return tone['id'], _summarise(res, a)


def _med(v, absval=False):
    v = [abs(x) if absval else x for x in v if x is not None]
    return round(float(np.median(v)), 2) if v else None


def _summarise(res, a):
    notes = res['notes']
    both = [n for n in notes if not n['ts'] and not n['rs']]
    res['counts'] = {'notes': len(notes), 'takeSilent': sum(n['ts'] for n in notes),
                     'renderSilent': sum(n['rs'] and not n['ts'] for n in notes),
                     'renderExtra': sum(n['ts'] and not n['rs'] for n in notes)}
    if both:
        off = float(np.median([n['diff'] for n in both]))
        res['offsetDb'] = round(off, 2)
        for n in both:
            n['lvl'] = round(n.pop('diff') - off, 2)
        lv = np.array([n['lvl'] for n in both])
        res['level'] = {'med': round(float(np.median(np.abs(lv))), 2), 'p90': round(float(np.percentile(np.abs(lv), 90)), 2),
                        'max': round(float(lv[np.argmax(np.abs(lv))]), 2)}
        ks = np.array([n['key'] for n in both], float)
        vs = sorted({n['vel'] for n in both})
        res['level']['keySlope'] = round(float(np.polyfit(ks, lv, 1)[0] * 12), 2) if np.ptp(ks) >= 12 else None
        if len(vs) > 1:
            hi = [n['lvl'] for n in both if n['vel'] == vs[-1]]
            lo = [n['lvl'] for n in both if n['vel'] == vs[0]]
            res['level']['velSpread'] = round(float(np.median(hi) - np.median(lo)), 2)
        pitched = [n['pc'] for n in both if n.get('pq') is not None and n['pq'] >= a.pitch_conf]
        res['med'] = {'sa': _med([n.get('sa') for n in both]), 'sb': _med([n.get('sb') for n in both]),
                      'ta': _med([n.get('ta') for n in both]), 'tb': _med([n.get('tb') for n in both]),
                      'eh': _med([n.get('eh') for n in both]), 'er': _med([n.get('er') for n in both]),
                      'ds': _med([n.get('ds') for n in both]), 'rr': _med([n.get('rr') for n in both]),
                      'att': _med([n.get('att') for n in both]), 'bal': _med([n.get('bal') for n in both]),
                      'pitch': _med(pitched), 'pitchAbsP90': round(float(np.percentile(np.abs(pitched), 90)), 1) if pitched else None,
                      'pitched': len(pitched)}
    return res


def score(r, glob_off):
    """Ranking aid (see the docstring)."""
    c = r.get('counts', {})
    bad = (c.get('renderSilent', 0) + c.get('renderExtra', 0)) / max(c.get('notes', 1), 1)
    if 'offsetDb' not in r:
        return round(30.0 * max(bad, 1.0), 2)
    m = r['med']
    s = abs(r['offsetDb'] - glob_off) + r['level']['med']
    s += np.mean([x for x in (m['sa'], m['sb']) if x is not None] or [0])
    s += (m['eh'] or 0) + 0.5 * (m['er'] or 0) + abs(m['pitch'] or 0) / 10 + 30 * bad
    return round(float(s), 2)


# ---- summary ---------------------------------------------------------------------------------
METRICS = [('balance', 'tone level - global offset, |dB|'), ('level', 'note level after tone offset, median |dB|'),
           ('sa', 'attack spectrum shape, dB'), ('sb', 'body spectrum shape, dB'), ('eh', 'level curve held, dB'),
           ('er', 'level curve release, dB'), ('pitch', 'pitch, |cents|'), ('score', 'score')]


def metric(r, k):
    if k == 'balance':
        return abs(r['balanceDb']) if r.get('balanceDb') is not None else None
    if k == 'level':
        return r.get('level', {}).get('med')
    if k == 'pitch':
        p = r.get('med', {}).get('pitch')
        return abs(p) if p is not None else None
    if k == 'score':
        return r.get('score')
    return r.get('med', {}).get(k)


def summarise(tones, g=None):
    """g: the global offset to judge tone balance against (default: the median over these tones;
    a subset run compared with a baseline takes the baseline's)."""
    offs = [r['offsetDb'] for r in tones.values() if 'offsetDb' in r]
    if g is None:
        g = float(np.median(offs)) if offs else 0.0
    for r in tones.values():
        r['balanceDb'] = round(r['offsetDb'] - g, 2) if 'offsetDb' in r else None
        r['score'] = score(r, g)
    s = {'globalOffsetDb': round(g, 2), 'tones': len(tones),
         'notes': sum(r.get('counts', {}).get('notes', 0) for r in tones.values()),
         'renderSilent': sum(r.get('counts', {}).get('renderSilent', 0) for r in tones.values()),
         'renderExtra': sum(r.get('counts', {}).get('renderExtra', 0) for r in tones.values()),
         'errors': {k: r['error'] for k, r in sorted(tones.items()) if r.get('error')}, 'metrics': {}}
    for k, label in METRICS:
        for grp, sel in (('all', lambda r: True), ('melodic', lambda r: not r['drum']), ('drums', lambda r: r['drum'])):
            v = [metric(r, k) for r in tones.values() if sel(r)]
            v = [x for x in v if x is not None]
            if v:
                s['metrics'].setdefault(k, {'label': label})[grp] = {
                    'median': round(float(np.median(v)), 2), 'p90': round(float(np.percentile(v, 90)), 2), 'n': len(v)}
        worst = sorted(((metric(r, k), i) for i, r in tones.items() if metric(r, k) is not None), reverse=True)[:25]
        s['metrics'].setdefault(k, {'label': label})['worst'] = [[i, tones[i]['name'], round(v, 2)] for v, i in worst]
    return s


def print_summary(s, tones, baseline=None):
    print(f"\n{s['tones']} tones, {s['notes']} notes; global offset {s['globalOffsetDb']:+.2f} dB; "
          f"SoundFont silent on {s['renderSilent']} notes, extra on {s['renderExtra']}; "
          f"tones not evaluated (missing preset or error): {len(s['errors'])}")
    print(f"{'metric':44s} {'all med':>8s} {'p90':>6s} {'melodic':>8s} {'drums':>7s}" + ('   base med' if baseline else ''))
    for k, label in METRICS:
        m = s['metrics'].get(k, {})
        row = f"{label:44s} {m.get('all', {}).get('median', float('nan')):8.2f} {m.get('all', {}).get('p90', float('nan')):6.2f}" \
              f" {m.get('melodic', {}).get('median', float('nan')):8.2f} {m.get('drums', {}).get('median', float('nan')):7.2f}"
        if baseline:
            row += f"   {baseline['summary']['metrics'].get(k, {}).get('all', {}).get('median', float('nan')):8.2f}"
        print(row)
    print('\nworst tones by score:')
    for i, name, v in s['metrics']['score']['worst']:
        r = tones[i]
        m = r.get('med', {})
        print(f"  {i:28s} {name:14s} score {v:6.1f}  bal {r.get('balanceDb') or 0:+6.1f}  lvl {r.get('level', {}).get('med') or 0:4.1f}"
              f"  shape {m.get('sa') or 0:4.1f}/{m.get('sb') or 0:4.1f}  curve {m.get('eh') or 0:4.1f}/{m.get('er') or 0:4.1f}"
              f"  pitch {m.get('pitch') or 0:+6.1f}  silent {r.get('counts', {}).get('renderSilent', 0)}")
    if baseline:
        bt = baseline['tones']
        common = [i for i in tones if i in bt and 'score' in bt[i]]
        d = sorted(((tones[i]['score'] - bt[i]['score'], i) for i in common))
        print(f'\nagainst the baseline ({len(common)} tones in both): score median change '
              f'{np.median([x for x, _ in d]) if d else 0:+.2f}; improved most:')
        for x, i in [e for e in d if e[0] < -0.05][:15]:
            print(f"  {i:28s} {tones[i]['name']:14s} {bt[i]['score']:6.1f} -> {tones[i]['score']:6.1f}")
        print('regressed most:')
        for x, i in [e for e in d[::-1] if e[0] > 0.05][:15]:
            print(f"  {i:28s} {tones[i]['name']:14s} {bt[i]['score']:6.1f} -> {tones[i]['score']:6.1f}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('sf2', nargs='+', help='ROM SoundFont files (a preset is taken from the first file that has it)')
    ap.add_argument('--takes', required=True, help='take root: <root>/<tone>/tone.json + kKKK_vVVV.wav')
    ap.add_argument('-o', '--output', required=True, help='JSON with per-tone and per-note metrics')
    ap.add_argument('--only', action='append', help='tone ids or directory names (glob, repeatable)')
    ap.add_argument('-j', '--jobs', type=int, default=min(10, os.cpu_count() or 1))
    ap.add_argument('--fmax', type=float, default=11000, help='highest 1/3-octave band edge compared (Hz)')
    ap.add_argument('--gain', type=float, default=1.0, help='FluidSynth gain')
    ap.add_argument('--rate', type=int, default=SR, help='FluidSynth sample rate (resampled to the takes\' 32 kHz); '
                    'FluidSynth\'s filter near Nyquist differs between 32 and 44.1/48 kHz')
    ap.add_argument('--pitch-conf', type=float, default=0.5, help='smallest spectrum correlation pitch is reported at')
    ap.add_argument('--baseline', help='an earlier output: print what changed (its global offset is used)')
    ap.add_argument('--global-offset', type=float, help='global offset (dB) for the tone balance, e.g. of a full run')
    ap.add_argument('--keep-renders', help='directory to keep each tone\'s FluidSynth render in')
    ap.add_argument('--tmp', default=None, help='scratch directory for MIDI files and renders')
    a = ap.parse_args()
    if a.keep_renders:
        os.makedirs(a.keep_renders, exist_ok=True)
    where = {}
    for f in a.sf2:
        for bank, prog, _ in sf2_presets(f):
            where.setdefault((bank, prog), f)
    paths = sorted(glob.glob(os.path.join(a.takes, '**', 'tone.json'), recursive=True))
    tones = []
    for p in paths:
        base = os.path.basename(os.path.dirname(p))
        t = load_tone(p)
        if a.only and not any(fnmatch.fnmatch(t['id'], g) or fnmatch.fnmatch(base, g) for g in a.only):
            continue
        tones.append(t)
    # biggest first: the pool finishes together
    tones.sort(key=lambda t: -len(t['notes']))
    jobs = [(t, where.get((128 if t['drum'] else t['msb'], t['program'])), a) for t in tones]
    print(f'{len(jobs)} tones, {sum(len(t["notes"]) for t in tones)} notes, {len(where)} presets in {len(a.sf2)} files; '
          f'{a.jobs} processes', flush=True)
    out, t0 = {}, time.time()
    with Pool(a.jobs) as pool:
        for i, (tid, r) in enumerate(pool.imap_unordered(eval_tone, jobs), 1):
            out[tid] = r
            m = r.get('med', {})
            print(f"[{i:4d}/{len(jobs)} {time.time() - t0:6.0f}s] {tid:28s} {r['name']:14s} "
                  + (f"off {r['offsetDb']:+6.1f} lvl {r['level']['med']:4.1f} shape {m['sa'] or 0:4.1f}/{m['sb'] or 0:4.1f} "
                     f"curve {m['eh'] or 0:4.1f}/{m['er'] or 0:4.1f} pitch {m['pitch'] or 0:+6.1f}" if 'offsetDb' in r
                     else r.get('error', 'nothing sounds'))
                  + (f"  silent {r['counts']['renderSilent']}" if r.get('counts', {}).get('renderSilent') else ''), flush=True)
    base = json.load(open(a.baseline)) if a.baseline else None
    s = summarise(out, a.global_offset if a.global_offset is not None else
                  base['summary']['globalOffsetDb'] if base else None)
    json.dump({'about': 'tools/sf2/rom_sf2_eval.py: ROM SoundFont (FluidSynth) against takes', 'sf2': a.sf2, 'takes': a.takes,
               'args': {k: v for k, v in vars(a).items() if k not in ('sf2', 'output')},
               'summary': s, 'tones': dict(sorted(out.items()))}, open(a.output, 'w'), separators=(',', ':'))
    print_summary(s, out, base)


if __name__ == '__main__':
    main()
