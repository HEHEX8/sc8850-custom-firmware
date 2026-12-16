#!/usr/bin/env python3
"""The SC-8850 tone model as decoded from the ROMs and the firmware's behaviour
(tools/rom/sc8850_tone_decode.py, tools/common/xp_probe.py): from a tone's partial bytes, a key and a
velocity, what the firmware programs into an XP voice. Every number here is a property of the
firmware (tables and formulas), none is fitted to a particular tone's sound.

Registers (XP): pitch in 16384 units per octave (playback ratio 1 at 0x38000); amplitude
linear, the product of the TVA envelope with the tone/partial/velocity levels.

Partial layout (0x6e bytes; offsets decoded so far):
  00 start delay (TIME table; 0xff = sounds at note-off)
  01 start delay velocity sensitivity (0x40 none; below: louder = later, above: louder = sooner;
        e.g. delay 0x30 = 0.99 s, sens 0x00: v20 0.48 s, v100 1.78 s; sens 0x7f: v100 0.55 s, v127 0.35 s;
        the key does not matter; firmware 0x9574-0x95ca of the internal ROM)
  02-03 multisample          0f pan            10 coarse tune (0x40 = 0, semitones)
  0a-0b LFO2 delay, 0c-0d LFO2 fade-in (u16: per 100 Hz tick the firmware steps a 0..0x10000 ramp
        by this much; delay first, then the depth ramps up over the fade; FFFF = at once, 0x1999 =
        0.1 s, 0x0800 = 0.32 s; xp_probe, MellowRhodes amp / Organ 2 pitch)
  12 random pitch: each note-on draws an offset, spread ~0.9 x value cents (0 = none; Honky-tonk)
  1a pitch envelope random: the pitch the envelope settles at is drawn per note, spread ~0.8 x
        value cents (the start level is not affected)
  38-39 TVF envelope depth as 8.8 fixed point (+0x39 = fraction, adds 0x39 / 256 of a depth unit)
  6b pan keyfollow: 1 = pan moves with the key, centred at key 60, ~0.7 pan steps per key
        (the "w" tones, St.Strings 2/3); 2-3 steeper and offset left (not used in the ROM)
  Never read beyond the note-on copy (read trace, GS 8850 map): 0e (FF / EF), 6c, 6d; 05, 07, 14
        are always 0.
  11 fine tune (cents, 0x40)  13 pitch keyfollow (0x40 + n: n x 10 %, n = 0..10): the effective
        key is 60 + coarse + (key - 60) x keyfollow (effective_key; the coarse tune is not scaled),
        its integer part picks the multisample zone (zone_key), the pitch follows the tuning table
        of the tone (header +0x0b) at the effective key (key_units, pitch_register)
  15 LFO1 pitch depth (bit 7: negative, the LFO inverted; low 7 bits: make_rom_sf2.lfo1_pitch_cents)
  32/33 TVF bias direction / level (fbias_true.json, bias_tvf_merged.json: measured unclamped)
  46 / 47 TVF envelope time keyfollow curve for T1-T4 / T5, 48 / 49 its depth (as 65-68, own table set)
  4f-52 velocity range (a, b, c, d: the voice sounds for a <= v <= c; the curve +0x4e bends v's
        place in a..c, which then maps onto the levels b..d: make_rom_sf2.velocity_db)
  53 TVA level (amplitude ~ (x/127)^2)            54/55 TVA bias direction / level (the bias
        scales the TVA level, which the firmware holds at 127 at most: amp_register)
  5a-5d TVA envelope levels L1-L4 (amplitude ~ (x/127)^2; L4 = sustain)
  5e-62 TVA envelope times T1-T5 (low 7 bits: TIME table; bit 7: straight line in amplitude,
        clear: exponential approach, time constant ~ duration / 11.3; T5 = release to 0)
  65 / 66 time keyfollow key curve for T1-T4 / T5 (0 = straight; 1-5 firmware tables, a separate
        set for T5: tva_time_keycurves.json)
  67 time keyfollow T1-T4, 68 T5 (0x40 + n: log2 factor = n curve[key]; curve 0: n (key - 64) 0.00155)
  69 velocity time T1-T2, 6a T3-T5 (0x40 + n: log2 factor = -n (v - 64) 0.0031, v the velocity the
        level sees: level_velocity)
Tone header (0x18 bytes before the first partial): 02 LFO1 waveform (low bits, as partial +06 for LFO2:
  0 triangle, 1 square, 2/4 saw (either direction), 3 sine, 5 random, 9 a half-depth shape; 0x20 a
  flag with no effect on a held note); 0a partials enabled (bit 0 partial 1, bit 1 partial 2; 4-partial
  tones: record +0x24 u32, partial 1 = bit 31); 00 tone level (amplitude ~ (x/127)^2); 01 bit 1:
  the TVA release runs on top of the T1-T4 envelope (which keeps moving after note-off) instead of
  replacing it (set, 0x07, on the piano tones; 0x00 / 0x01 elsewhere);
  0b tuning mode (low 2 bits): 0 equal temperament, 1 piano stretch, 2 standard stretch (the
  key table of pitch_K.json), 3 mild stretch (pitch_tuning.json).
Multisample: per zone level (amplitude ~ (x/127)^2) in the record's last 32 bytes.
Firmware curve tables (key / velocity indexed, data ROM 0x12646e-0x12906e): local/definitions/rom_curve_tables.json.
Sample record: +16-21 are never read while playing (+20 is always 2); +4-5 fine pitch in 0.1 cent, 1024 = 0; +14-15 the same for the loop: once the voice
  passes the loop start the firmware adds it to the pitch (loop_fine_units).
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_rom import Rom  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
DEFS = os.path.join(ROOT, 'local', 'definitions')
DATA = os.path.join(paths.ROMS, 'sc8850_data.bin')
UNITS = 16384 / 12          # pitch units per semitone
PITCH_OFFSET = -16.2        # the firmware's constant (about -1.2 cents)
PITCH_CEIL = 0x3fffe        # the highest pitch register the firmware writes (2 octaves over the sample)
KEY_LO, KEY_HI = -60 * UNITS, 67 * UNITS    # key + fine tune are held between keys 0 and 127

_rom = None
_K = None
_TT = None
_TUNE = None


def rom():
    global _rom
    if _rom is None:
        _rom = Rom(DATA)
    return _rom


def key_table():
    """Pitch units of each key relative to key 60 (the firmware's slightly stretched scale)."""
    global _K
    if _K is None:
        _K = np.array(json.load(open(os.path.join(DEFS, 'pitch_K.json')))['K'])
    return _K


def time_table():
    """Envelope time (s) for each time value 0..127 (linear-segment duration)."""
    global _TT
    if _TT is None:
        raw = json.load(open(os.path.join(DEFS, 'tva_tables_raw.json')))['lin_all']
        _TT = np.array([raw[str(i)] for i in range(128)])
    return _TT


def tuning_table(mode):
    """The firmware's tuning table for a tuning mode (tone header +0x0b, low 2 bits): units re
    equal temperament at each effective key 0..127 (pitch_tuning.json; mode 0 is exactly equal)."""
    global _TUNE
    if _TUNE is None:
        raw = json.load(open(os.path.join(DEFS, 'pitch_tuning.json')))['units']
        _TUNE = {int(m): np.array(v, float) for m, v in raw.items()}
        _TUNE[0] = np.zeros(128)
    return _TUNE[mode & 3]


def tuning_mode(header):
    """Tuning mode of a tone (header +0x0b); without a header the standard stretch (mode 2)."""
    return 2 if header is None else header[0x0b] & 3


def sample_fine_units(n):
    r = rom()
    rec = r.d[r.samples_at + n * 22:r.samples_at + n * 22 + 22]
    return (int.from_bytes(rec[4:6], 'big') - 1024) * UNITS / 1000


def loop_fine_units(n):
    """Pitch the firmware adds once the voice has entered the sample's loop (record +14-15)."""
    r = rom()
    rec = r.d[r.samples_at + n * 22:r.samples_at + n * 22 + 22]
    return (int.from_bytes(rec[14:16], 'big') - 1024) * UNITS / 1000


def zone_level(ms, key):
    r = rom()
    o = 0xb4500 + ms * 0x8c
    keys = list(r.d[o + 12:o + 44])
    i = next(i for i, hi in enumerate(keys) if key <= hi)
    return r.d[o + 108 + i]


def zone(ms, key):
    return next(z for z in rom().multisample(ms)['zones'] if z['lo'] <= key <= z['hi'])


def effective_key(p, key):
    """The key a partial plays at: 60 + coarse (+0x10) + (key - 60) x keyfollow (+0x13, tenths)."""
    return 60 + (p[0x10] - 0x40) + (key - 60) * (p[0x13] - 0x40) / 10


def zone_key(p, key):
    """The key the firmware picks the multisample zone with: the effective key rounded down and held
    in 0..127. With keyfollow 0 the keys below 60 land just under 60 + coarse (an exact zone
    boundary there takes the zone beneath). Measured with tools/common/xp_probe.py (coarse -24..+12,
    keyfollow 0-10, keys 21-108 on Saw Wave: every key's sample)."""
    c, kf = p[0x10] - 0x40, p[0x13] - 0x40
    x10 = 10 * (60 + c) + (key - 60) * kf              # 10 x effective key
    zk = x10 // 10
    if kf == 0 and key < 60:
        zk -= 1
    return int(np.clip(zk, 0, 127))


def key_units(ek, mode, fine_units=0.0):
    """Pitch (units re key 60) of effective key ek plus a fine tune, as the firmware forms it: the
    tuning table of the mode, interpolated (the key's integer part held in 0..127, its fraction
    kept; an effective key at or below 0 with no fraction plays key 0 as is), then key + fine tune
    held between keys 0 and 127 (xp_probe: coarse -48..+48, all keys, the four modes)."""
    T = tuning_table(mode)
    i = int(np.floor(ek))
    f = ek - i
    if i >= 127:
        i, f = 127, 0.0
    if i <= 0 and f == 0:
        u = KEY_LO
    else:
        i = max(i, 0)
        u = (i + f - 60) * UNITS + T[i] + f * (T[min(i + 1, 127)] - T[i])
    return float(np.clip(u + fine_units, KEY_LO, KEY_HI))


def pitch_register(p, key, header=None, in_loop=False):
    """The sustained pitch register for a partial (bytes p) at a key, without envelopes/LFO: the
    tone's tuning table (header +0x0b) at the effective key plus the fine tune, less the zone's
    root, plus the sample's fine pitch (and its loop fine pitch once the loop plays: in_loop);
    never above PITCH_CEIL. header None: the standard stretch (mode 2)."""
    ms = int.from_bytes(p[2:4], 'big')
    z = zone(ms, zone_key(p, key))
    u = key_units(effective_key(p, key), tuning_mode(header), (p[0x11] - 0x40) * UNITS / 100)
    reg = 0x38000 + u - (z['root'] - 60) * UNITS + sample_fine_units(z['sample'])
    if in_loop:
        reg += loop_fine_units(z['sample'])
    return min(reg, PITCH_CEIL)


_TKC = None


def time_key_curve(curve, release=False, kind='tva'):
    """The firmware's envelope time keyfollow curve selected by a partial's curve byte (TVA +65 for
    T1-T4, +66 for T5, which reads its own table set): log2 time factor per unit of depth n at keys
    0..127, or None for curve 0, the straight (key - 64) 0.00155 (tva_time_keycurves.json, measured
    on the firmware)."""
    global _TKC
    if _TKC is None:
        raw = json.load(open(os.path.join(DEFS, 'tva_time_keycurves.json')))
        _TKC = {s: {int(k): np.array(v, float) / raw['scale'] for k, v in raw[s].items()} for s in ('t14', 't5', 'tvf')}
    if kind == 'tvf':                   # the TVF envelope: one set for T1-T4 and T5
        return _TKC['tvf'].get(int(curve))
    return _TKC['t5' if release else 't14'].get(int(curve))


def time_factor_key(n, key, curve=0, release=False, kind='tva'):
    c = time_key_curve(curve, release, kind) if curve else None
    if c is None:
        return 2.0 ** (n * (key - 64) * 0.00155)
    return 2.0 ** (n * float(np.interp(key, np.arange(128), c)))


def time_factor_vel(n, vel):
    """Velocity time sensitivity n (+0x69/+0x6a TVA, +0x4b/+0x4c TVF, 0x40 + n) at the velocity the
    envelope sees (TVA: level_velocity; TVF: make_rom_sf2.tvf_velocity): log2 factor -n (vel - 64)
    0.0031, not limited (xp_probe: n +-10 at velocity 127 gives -+1.96, where a limit of 1.53 was
    assumed; the ROM uses |n| <= 10, beyond which the firmware is not linear in n)."""
    return 2.0 ** float(-n * (vel - 64) * 0.0031)


_VC = None


def vel_curve(kind, v):
    """The firmware's velocity curve `kind` (+0x4e, TVA; +0x2e, TVF) as a 0..1 factor at velocity v
    (type 0: v/127; vel_curves.json); the TVA level takes its square."""
    global _VC
    if _VC is None:
        _VC = json.load(open(os.path.join(DEFS, 'vel_curves.json')))
    tab = _VC['db'].get(str(kind), _VC['db']['0'])
    return 10 ** (float(np.interp(v, _VC['vels'], tab)) / 40)


def level_velocity(p, v):
    """The velocity (0..127) a partial's TVA sees for key velocity v, level and envelope times alike:
    v's place in the range a..c (+0x4f, +0x51) as a velocity, through the curve +0x4e, mapped onto
    b..d (+0x50, +0x52). The partial sounds for a <= v <= c. (xp_probe: the level for curves 0-6 and 9;
    the T3 time of a straight fall for curves 0-6, ranges (40,0,127,127), (0,60,127,127), (0,0,100,127),
    within 0.03 in log2.)"""
    a, b, c, d = p[0x4f:0x53]
    u = 127 * (v - a) / max(c - a, 1)
    g = vel_curve(p[0x4e], float(np.clip(u, 1, 127))) if u >= 1 else 0.0
    return b + g * (d - b)


def tva_envelope(p, key, vel):
    """Segments [(duration s, target amplitude 0..1, linear?)] for T1-T4 and the release."""
    TT = time_table()
    ve = level_velocity(p, vel)
    lv = [(x / 127) ** 2 for x in p[0x5a:0x5e]]
    kf14, kf5 = p[0x67] - 0x40, p[0x68] - 0x40
    v12, v35 = p[0x69] - 0x40, p[0x6a] - 0x40
    segs = []
    for i in range(5):
        b = p[0x5e + i]
        kf = time_factor_key(kf5, key, p[0x66], True) if i == 4 else time_factor_key(kf14, key, p[0x65])
        dur = TT[b & 0x7f] * kf * time_factor_vel(v12 if i < 2 else v35, ve)
        segs.append((float(dur), lv[i] if i < 4 else 0.0, bool(b & 0x80)))
    return segs


def release_runs(hdr):
    """Whether a tone's TVA release multiplies the still-running T1-T4 envelope (header 01 bit 1)."""
    return bool(hdr[1] & 2)


def envelope_curve(segs, t, off, running=False):
    """Amplitude (0..1 of the envelope) at times t (s) for a note released at `off`; running: the
    release multiplies the T1-T4 envelope, which carries on (release_runs), else it starts from the
    level at note-off."""
    t = np.asarray(t, float)
    out = np.zeros_like(t)
    level, now = 0.0, 0.0
    marks = []
    for dur, target, lin in segs[:4]:
        marks.append((now, dur, level, target, lin))
        level, now = target, now + dur
    sustain = level

    def seg_value(tt, start, dur, a, b, lin):
        x = np.clip((tt - start) / max(dur, 1e-6), 0, 1)
        if lin:
            return a + (b - a) * x
        return b + (a - b) * np.exp(-x * 11.3)

    for i, tt in enumerate(t):
        if tt < off or running:
            v = sustain
            for start, dur, a, b, lin in marks:
                if tt < start + dur:
                    v = seg_value(tt, start, dur, a, b, lin)
                    break
            out[i] = v
    dur, _, lin = segs[4]
    m = t >= off
    if running:
        out[m] *= seg_value(t[m], off, dur, 1.0, 0.0, lin)
        return out
    # value at note-off, then the release
    v_off = envelope_curve(segs, [off - 1e-9], np.inf)[0] if np.isfinite(off) else 0.0
    out[m] = seg_value(t[m], off, dur, v_off, 0.0, lin)
    return out


# ---- levels, bias, filter ------------------------------------------------------------------
AMP_FULL = 262144 * 1.04    # amp register for tone/partial/zone/envelope/velocity all at 127


def _bias_tables():
    raw = json.load(open(os.path.join(DEFS, 'misc_tables_raw.json')))
    out = {}
    for kind in ('abias', 'fbias'):
        by = {}
        for dr, key, val in raw[kind]:
            by.setdefault(dr, {})[key] = val
        ref = by[2]
        tab = {}
        for dr, r in by.items():
            ks = sorted(r)
            if kind == 'abias':
                v = [20 * np.log10(max(r[k], 1) / max(ref[k], 1)) for k in ks]
            else:
                v = [(r[k] - ref[k]) / UNITS for k in ks]
            tab[dr] = np.interp(np.arange(128), ks, v)
        out[kind] = tab
    return out


_BIAS = None


_PAIRS = None


def bias(kind, direction, level_byte, key):
    """TVA bias (dB) or TVF bias (semitones) at a key: the firmware's response for this
    (direction, level) pair (bias_tables.json, every pair the tones use); other pairs scale the
    level +10 response."""
    global _BIAS, _PAIRS
    if _PAIRS is None:
        raw = json.load(open(os.path.join(DEFS, 'bias_tables.json')))
        # the TVA tables re-measured at partial level 40, below the level-127 limit (the first
        # measurement's boosts stopped at +2.98 dB, its partial's own limit)
        tva40 = os.path.join(DEFS, 'bias_tva_l40.json')
        if os.path.exists(tva40):
            raw['tva'] = json.load(open(tva40))['tva']
        # 15 TVF pairs stopped at +42.4 semitones (the filter's top at the first measurement's cutoff):
        # above that, a measurement at cutoff 20
        tvfm = os.path.join(DEFS, 'bias_tvf_merged.json')
        if os.path.exists(tvfm):
            raw['tvf'].update(json.load(open(tvfm))['tvf'])
        ks = raw['keys'][1:]                   # key 0 is not measured reliably
        _PAIRS = {k2: {pr: np.interp(np.arange(128), ks, v[1:]) for pr, v in raw[k1].items()}
                  for k1, k2 in (('tva', 'abias'), ('tvf', 'fbias'))}
        # every key of the TVF pairs measured unclamped at cutoff bytes 1, 64 and 127 (exact SVF tuning)
        true = os.path.join(DEFS, 'fbias_true.json')
        if os.path.exists(true):
            _PAIRS['fbias'].update({pr: np.array(v, float) for pr, v in json.load(open(true))['pairs'].items()})
    tab = _PAIRS[kind].get(f'{direction},{level_byte}')
    if tab is not None:
        return float(tab[int(np.clip(key, 0, 127))])
    if _BIAS is None:
        _BIAS = _bias_tables()
    tab = _BIAS[kind].get(direction)
    if tab is None:
        return 0.0
    return float(tab[int(np.clip(key, 0, 127))]) * (level_byte - 0x40) / 10


def amp_register(header, p, key, vel, env_level=None):
    """The amp register the TVA settles at (sustain, or env_level 0..127) for a partial."""
    ms = int.from_bytes(p[2:4], 'big')
    k = zone_key(p, key)
    lv = p[0x5d] if env_level is None else env_level
    # the TVA level bias scales the partial level (+0x53), which the firmware limits to 127: a boost
    # stops where the level reaches 127 (checked on the firmware for partial levels 80-127)
    level = min(127.0, p[0x53] * 10 ** (bias('abias', p[0x54], p[0x55], key) / 40))
    g = (header[0] / 127) ** 2 * (level / 127) ** 2 * (vel / 127) ** 2 * (lv / 127) ** 2 * (zone_level(ms, k) / 127) ** 2
    return AMP_FULL * g


def cutoff_register(p, key):
    """The TVF cutoff register without envelope/LFO (0x2dddc = 440 Hz at cutoff 64)."""
    c = p[0x2f] - 64 + bias('fbias', p[0x32], p[0x33], key) + int.from_bytes(p[0x34:0x36], 'big', signed=True) * 0
    return 0x2dddc + c * UNITS
