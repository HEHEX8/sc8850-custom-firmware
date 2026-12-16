"""Partials whose TVF is not a low-pass (filter type +0x31: 1 high-pass, 2 band-pass, 4 peak; 3 none),
for tools/sf2/make_rom_sf2.py. SoundFont 2.04 has only a resonant low-pass, so the XP filter is baked into
copies of the ROM samples; everything else about the partial (level, TVA, pitch, LFOs, pan) stays as
make_rom_sf2 plays any partial.

The XP voice filter (gearmulator custom_chips/xp, XP::stepVoiceFilter) is a Chamberlin state-variable
filter at 32 kHz, Q19 coefficients, 24-bit saturating state:
    lp' = lp + f bp;  hp = x - lp' - q bp;  bp' = bp + f hp
filterConfig bits 10-11 pick the output: 0 lp', 1 bp', 2 hp, 3 hp - lp'. What the firmware writes
(emulator register traces of every affected partial and note, and one-byte ROM patch experiments):
- type 0/5/6 -> mode 0; 1 -> mode 2 (high-pass); 2 -> mode 1 (band-pass); 4 -> mode 3 (hp - lp: a
  peak of 2/q at the cutoff, 1 elsewhere, low frequencies inverted); 3 -> mode 2 with f = 0 (the input
  passes unchanged: no filter, as the SoundFont already plays it).
- damping q = max(res, 4) / 64 for types 1, 2, 4 (res 0-4 all give 0.0625; the res-64 auto table is the
  low-pass's only).
- cutoff: semitones s = cutoff byte - 64 + TVF bias(key) + TVF envelope, the coefficient tuned exactly:
  f = 2 sin(pi fc / 32000), fc = 440 Hz x 2^(s / 12) (register 0x38000 + 16384 log2(2 f)); s at least
  -64 (register 0x1888c); f at most where f^2 + f q = 2 (the SVF's stability bound: res 0/20/64/100/127
  top at f 1.383/1.266/1.000/0.834/0.735). The model's linear 16384/12 register units per semitone run
  0.2-1.6 semitones high above 2 kHz and its cutoff_limit is off by up to 0.2 semitone.
- TVF envelope levels (L - 64) / 63 x depth semitones (x the velocity factor): depth 0 moves nothing
  (the model's depth + 0.5 is half a semitone high at every level).
- TVF bias: local/definitions/fbias_true.json, measured on the emulator at cutoff bytes 1, 64 and 127
  (the three agree to 0.004 semitone where unclamped: the bias adds in semitones before the tuning);
  bias_tables.json was measured on a partial whose cutoff clamps at the top and bottom, so it saturates
  (11,74: +64 semitones above key 68, not +42.4; 4,82: up to +57.6; 5,84: +-88; 6,44: -96).
Every rule is exact against the emulator's registers for static cutoffs (median 0.000 semitone, drums
included). A copy is the XP filter applied at the output frequency the sample plays at (the zone's
reference key and velocity):
- 'bake': one cutoff (the loudness-weighted best for the note), frequency domain, loops in steady state
  after a lead-in the filter settles over. The copy's filter moves with the transposition, the module's
  with the TVF bias only: key ranges are split where the 1/3-octave shape would be TOL off at their ends
  (at most KMAX copies, ZONE_BUDGET bytes, per multisample zone), the level part rides on a key-number
  modulator on the attenuation.
- 'dyn': the TVF envelope moves the cutoff: the copy is the SVF run in the time domain at the output
  rate with the firmware's cutoff per 10 ms tick, then brought back to the sample's rate; the loop starts
  once the envelope has settled (at most DYN_MAX_LEAD s), holding the steady state.
- 'avg': an LFO sweeps the cutoff: the copy has the note's mean power response (SoundFont cannot sweep
  a high-pass or band-pass; a single cutoff cannot stand for a resonant band-pass swept over octaves).
- 'skip': the filter changes the tone by less than SKIP_DB (model estimate): played unfiltered.
"""
import os
import sys
import json
import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401

import sc8850_model as M

SR = 32000
MODE = {1: 2, 2: 1, 4: 3}            # tone filter type -> XP output (0 lp, 1 bp, 2 hp, 3 hp - lp)
BAKED = tuple(MODE)
RES_MIN = 4                           # damping res/64, res below 4 as 4 (emulator: res 0-4 all give q = 0.0625)


def sin_reg(semis):
    fc = 440.0 * 2 ** (np.asarray(semis, float) / 12)
    s = np.sin(np.pi * np.minimum(fc, SR / 2) / SR)
    return 0x38000 + 16384 * np.log2(4 * np.maximum(s, 1e-12))


def coef(reg):
    return np.minimum(2.0 ** ((np.asarray(reg, float) - 0x38000) / 16384) * 0.5, 1.9)


def damping(p):
    return max(p[0x30], RES_MIN) / 64


def H(mode, f, q, F):
    """Complex response of XP output `mode` (0 lp, 1 bp, 2 hp, 3 hp - lp) at F Hz (32 kHz)."""
    z1 = np.exp(-2j * np.pi * np.asarray(F, float) / SR)
    den = (1 - z1) ** 2 + f * q * z1 * (1 - z1) + f * f * z1
    if mode == 0:
        return f * f * z1 / den
    if mode == 1:
        return f * (1 - z1) / den
    hp = (1 - z1) ** 2 / den
    return hp if mode == 2 else hp - f * f * z1 / den


# ---- baking ----------------------------------------------------------------------------------
def _settle(f, q):
    """Samples the filter's transient needs to fall 80 dB (slowest pole)."""
    r = float(np.max(np.abs(np.roots([1, f * f + f * q - 2, 1 - f * q]))))
    if r >= 1 - 1e-9:
        return 1 << 16
    return int(min(np.ceil(np.log(1e-4) / np.log(r)), 1 << 16)) + 64


def _linear(x, resp):
    n = 1 << int(np.ceil(np.log2(len(x) * 2 + 1024)))
    return np.fft.irfft(np.fft.rfft(x, n) * resp(np.fft.rfftfreq(n, 1 / SR)), n)[:len(x)]


def bake(x, loop, mode, reg, q, ratio):
    """(data, loop) of sample x (32 kHz; loop (start, end) or None) as XP output `mode` with cutoff
    register `reg` and damping q gives it when the sample plays at `ratio` (frequency nu of the
    sample sounds at ratio x nu). Loops: the steady state (the loop's harmonics times the response),
    entered after a lead-in long enough for the filter's response to the attack to die away."""
    f = float(coef(reg))
    resp = lambda nu: H(mode, f, q, ratio * nu)
    x = np.asarray(x, float)
    if not loop:
        return _linear(x, resp), None
    ls, le = loop
    L = le - ls
    cyc = x[ls:le]
    steady = np.fft.irfft(np.fft.rfft(cyc) * resp(np.fft.rfftfreq(L, 1 / SR)), L)
    lead = int(np.ceil(_settle(f, q) * ratio))
    reps = -(-lead // L) + 1
    y = _linear(np.concatenate([x[:le]] + [cyc] * reps), resp)
    start = ls + lead
    return np.concatenate([y[:start], np.roll(steady, -(lead % L))]), (start, start + L)


# ---- the firmware's cutoff over a note -------------------------------------------------------
_FB = None


def fbias(direction, level, key):
    """TVF bias (semitones): local/definitions/fbias_true.json (measured unclamped) where it has the
    pair, else the model's table."""
    global _FB
    if _FB is None:
        path = os.path.join(M.DEFS, 'fbias_true.json')
        _FB = json.load(open(path))['pairs'] if os.path.exists(path) else {}
    tab = _FB.get(f'{direction},{level}')
    if tab is not None:
        return float(tab[int(np.clip(key, 0, 127))])
    return M.bias('fbias', direction, level, key)


def base_semis(p, key):
    return p[0x2f] - 64 + fbias(p[0x32], p[0x33], key)


def env_semis(p, key, vel, t):
    """TVF envelope offset (semitones) at times t while held (make_rom_sf2.tvf_env: depth D, not
    D + 0.5; the curved velocity on the time sensitivity; the TVF's own time keyfollow curves)."""
    import make_rom_sf2 as B
    if not p[0x38]:
        return np.zeros_like(np.asarray(t, float))
    return np.interp(t, B.T_GRID, B.tvf_env(p, key, vel)[0])


def lfo_cents(hdr, p):
    """Depth (cents, +-) of the LFOs on the cutoff: LFO1 (the tone's, when it runs) and LFO2."""
    s16 = lambda o: int.from_bytes(p[o:o + 2], 'big', signed=True)
    c = 0.0
    if int.from_bytes(hdr[8:10], 'big'):
        c += abs(s16(0x34)) * 0.389
    if int.from_bytes(p[8:10], 'big'):
        c += abs(s16(0x36)) * 0.389
    return c


def reg_limit(p):
    """Top of the cutoff register: the firmware keeps the SVF stable, f^2 + f q <= 2 (emulator: res 0,
    20, 64, 100, 127 give f 1.383, 1.266, 1.000, 0.834, 0.735, each on that bound)."""
    q = damping(p)
    f = (-q + np.sqrt(q * q + 8)) / 2
    return 0x38000 + 16384 * np.log2(2 * f)


def cutoff_reg(p, semis):
    """The cutoff register for a cutoff of `semis` semitones from 440 Hz: floor -64 semitones
    (emulator: 0x1888c), top reg_limit."""
    return np.minimum(sin_reg(np.maximum(semis, -64.0)), reg_limit(p))


# ---- the static filter a copy bakes ----------------------------------------------------------
G24 = 40 * 2 ** (np.arange(205) / 24)                      # 1/24 octave, 40 Hz - 15.4 kHz (output)
BAND = np.floor(3 * np.log2(G24 / 63) + 0.5).astype(int)   # 1/3-octave band of each (as the evaluation)
TS = np.arange(0.005, 1.5, 0.01)
_CONTENT = {}
_PLAY = {}


def playable(n):
    """(x, loop) of ROM sample n as make_rom_sf2 stores it (make_rom_sf2.rom_signal)."""
    import make_rom_sf2 as B
    if n not in _PLAY:
        if len(_PLAY) >= 256:
            _PLAY.pop(next(iter(_PLAY)))
        _PLAY[n] = B.rom_signal(n)[:2]
    return _PLAY[n]


def energy(n, t):
    """Mean square of sample n (loop repeated) around sample times t (s)."""
    x, loop = playable(n)
    x = np.asarray(x, float)
    need = int((np.max(t) + 0.05) * SR) + 320
    if loop and len(x) < need:
        ls, le = loop
        x = np.concatenate([x[:le]] + [x[ls:le]] * (-(-(need - len(x)) // max(le - ls, 1))))
    m = len(x) // 320
    e = (x[:m * 320] ** 2).reshape(m, 320).mean(axis=1) if m else np.zeros(1)
    return np.interp(np.asarray(t) * SR / 320, np.arange(len(e)), e, right=0.0)


def content(n):
    """Power of sample n's first 1.5 s (loop unrolled) per 1/24 octave of G24 (sample frequency)."""
    if n not in _CONTENT:
        x, loop = playable(n)
        x = np.asarray(x, float)
        need = int(1.5 * SR)
        if loop and len(x) < need:
            ls, le = loop
            x = np.concatenate([x[:le]] + [x[ls:le]] * (-(-(need - len(x)) // max(le - ls, 1))))
        seg = x[:need]
        if len(seg) < 256:
            seg = np.r_[seg, np.zeros(256 - len(seg))]
        P = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
        fr = np.fft.rfftfreq(len(seg), 1 / SR)
        idx = np.round(24 * np.log2(np.maximum(fr, 1) / 40)).astype(int)
        ok = (idx >= 0) & (idx < len(G24))
        e = np.zeros(len(G24))
        np.add.at(e, idx[ok], P[ok])
        _CONTENT[n] = e / max(e.sum(), 1e-30)
    return _CONTENT[n]


def out_content(n, ratio):
    """content(n) as heard at `ratio`, on G24 output frequencies."""
    return np.interp(np.log2(G24 / ratio), np.log2(G24), content(n), left=0, right=0)


def bands(P):
    b = np.zeros(24)
    ok = (BAND >= 0) & (BAND < 24)
    np.add.at(b, BAND[ok], P[ok])
    return b


def band_err2(spec, Pt, Pb):
    """(1/3-octave shape RMS dB over the bands within 30 dB of either peak, level dB) of power
    responses Pb against Pt applied to content `spec` (all on G24)."""
    bt, bb = bands(spec * Pt), bands(spec * Pb)
    if bt.max() <= 0 or bb.max() <= 0:
        return 0.0, 0.0
    tdb, bdb = 10 * np.log10(bt + 1e-30), 10 * np.log10(bb + 1e-30)
    m = (tdb > tdb.max() - 30) | (bdb > bdb.max() - 30)
    d = (bdb - tdb)[m]
    return float(np.sqrt(((d - d.mean()) ** 2).mean())), float(10 * np.log10(bb.sum() / bt.sum()))


def band_err(spec, Pt, Pb):
    """Shape and level combined (RMS), dB."""
    sh, lv = band_err2(spec, Pt, Pb)
    return float(np.hypot(sh, lv))


PH = np.sin(2 * np.pi * (np.arange(8) + 0.5) / 8)          # LFO phases the average takes


BANDM = np.zeros((24, len(G24)))
for _i, _b in enumerate(BAND):
    if 0 <= _b < 24:
        BANDM[_b, _i] = 1.0


def H2(mode, f, q, F):
    """|H|^2 for an array of coefficients f (rows) at frequencies F (columns)."""
    f = np.asarray(f, float)[:, None]
    return np.abs(H(mode, f, q, np.asarray(F, float)[None, :])) ** 2


def band_errs(spec, Pt, Pbs):
    """band_err of each row of Pbs against Pt, vectorized."""
    bt = BANDM @ (spec * Pt)
    bb = (spec[None, :] * Pbs) @ BANDM.T
    tdb = 10 * np.log10(bt + 1e-30)
    bdb = 10 * np.log10(bb + 1e-30)
    m = (tdb[None, :] > tdb.max() - 30) | (bdb > bdb.max(axis=1, keepdims=True) - 30)
    d = np.where(m, bdb - tdb[None, :], 0.0)
    cnt = m.sum(axis=1)
    mean = d.sum(axis=1) / np.maximum(cnt, 1)
    sh = np.sqrt((np.where(m, (d - mean[:, None]) ** 2, 0.0)).sum(axis=1) / np.maximum(cnt, 1))
    lv = 10 * np.log10(bb.sum(axis=1) / max(bt.sum(), 1e-30))
    return np.hypot(sh, lv)


def static_semis(hdr, p, key, vel, n, ratio):
    """The cutoff (semitones from 440 Hz) of the static filter closest to what the note's moving
    cutoff does over it (TVF envelope, LFOs), judged on the sample's content: the time average of
    |H|^2 weighted by loudness (TVA^2 x the sample's energy), 0.05-1.5 s."""
    mode, q = MODE[p[0x31]], damping(p)
    base = base_semis(p, key)
    env = env_semis(p, key, vel, TS)
    lfo = lfo_cents(hdr, p) / 100
    if np.ptp(env) < 0.05 and lfo < 0.05:
        return float(base + env[0])
    amp = M.envelope_curve(M.tva_envelope(p, key, vel), TS, np.inf)
    w = amp ** 2 * energy(n, TS * ratio) + 1e-30
    spec = out_content(n, ratio)
    s = (base + env)[:, None] + lfo * PH[None, :]
    wt = np.repeat(w, len(PH)) / (w.sum() * len(PH))
    regs = cutoff_reg(p, s.ravel())
    ur, inv = np.unique(np.round(regs / 16), return_inverse=True)
    wsum = np.bincount(inv, weights=wt, minlength=len(ur))
    P = wsum @ H2(mode, coef(ur * 16), q, G24)
    grid = np.arange(np.floor(s.min() * 8) / 8, np.ceil(s.max() * 8) / 8 + 0.125, 0.125)
    errs = band_errs(spec, P, H2(mode, coef(cutoff_reg(p, grid)), q, G24))
    return float(grid[int(np.argmin(errs))])


def mismatch(p, n, key, ratio, semis, ref_ratio, ref_semis, both=False):
    """dB error at `key` (playing at `ratio`, true static cutoff `semis`) of a copy baked for
    (ref_ratio, ref_semis): the baked response moves with the transposition. both: (shape, level)."""
    mode, q = MODE[p[0x31]], damping(p)
    spec = out_content(n, ratio)
    Pt = np.abs(H(mode, float(coef(cutoff_reg(p, semis))), q, G24)) ** 2
    Pb = np.abs(H(mode, float(coef(cutoff_reg(p, ref_semis))), q, G24 * ref_ratio / ratio)) ** 2
    return band_err2(spec, Pt, Pb) if both else band_err(spec, Pt, Pb)


# ---- zones -----------------------------------------------------------------------------------
TOL = 1.0                                           # dB (1/3-octave shape) a baked copy may be off at a key range's ends
REG_Q = 32                                          # baked cutoffs shared to 32 register units (~2.3 cents)
_COPY = {}


def ratio_of(p, key):
    return 2 ** ((M.pitch_register(p, key) - 0x38000) / 16384)


def copy_key(p, n, semis, ratio):
    """Sample key of the copy of ROM sample n baked with p's filter at `semis`, played at `ratio`,
    with the power-of-two scale that keeps its peak within 0.9: ('bake', n, mode, reg / REG_Q,
    q x 1024, ratio cents / 5, scale exponent)."""
    mode, q = MODE[p[0x31]], damping(p)
    rq = int(round(float(cutoff_reg(p, semis)) / REG_Q))
    rc = int(round(1200 * np.log2(ratio) / 5))
    qq = int(round(q * 1024))
    k = ('bake', int(n), mode, rq, qq, rc)
    if k not in _COPY:
        y, loop = copy_data(k)
        pk = float(np.abs(y).max()) if len(y) else 0.0
        e = max(0, int(np.ceil(np.log2(pk / 0.9)))) if pk > 0.9 else 0
        _COPY[k] = e
        if len(_COPY) > 4096:
            _COPY.pop(next(iter(_COPY)))
    return k + (_COPY[k],)


_DATA = {}


def copy_data(k):
    """(data, loop) of a bake key (without the scale)."""
    k = k[:6]
    if k not in _DATA:
        _, n, mode, rq, qq, rc = k
        x, loop = playable(n)
        _DATA.clear()
        _DATA[k] = bake(x, loop, mode, rq * REG_Q, qq / 1024, 2 ** (rc * 5 / 1200))
    return _DATA[k]


def sample_data(k):
    """(data, loop, root) of a SoundFont sample key: a ROM sample number or a bake key."""
    if isinstance(k, tuple) and k[0] == 'dyn':
        y, loop = dyn_data(k)
        y = y * 2.0 ** -k[6]
        n = k[1]
    elif isinstance(k, tuple) and k[0] == 'avg':
        y, loop = avg_data(k)
        y = y * 2.0 ** -k[7]
        n = k[1]
    elif isinstance(k, tuple):
        y, loop = copy_data(k)
        y = y * 2.0 ** -k[6]
        n = k[1]
    else:
        y, loop = playable(k)
        n = k
    root = M.rom().sample(n)['root']
    y = np.asarray(y, float)
    # 8 guard points after the loop: the loop again (tiled where it is shorter than 8 points)
    data = np.concatenate([y[:loop[1]], np.resize(y[loop[0]:loop[1]], 8)]) if loop else np.concatenate([y, np.zeros(8)])
    return data, loop, root


def sample_name(k):
    if isinstance(k, tuple) and k[0] == 'dyn':
        return f"SC8850 {k[1]} D{k[3]}v{k[4]}"
    if isinstance(k, tuple) and k[0] == 'avg':
        return f"SC8850 {k[1]} A{k[4]}v{k[5]}"
    if isinstance(k, tuple):
        return f"SC8850 {k[1]} {'LBHP'[k[2]]}{k[3]:x}"
    return f'SC8850 {k}'


def sample_order(k):
    return (1, k[1], str(k)) if isinstance(k, tuple) else (0, k, '')


def moves_with_velocity(p):
    return bool(p[0x38]) and (p[0x4a] != 0x40 or any(x != 0x40 for x in p[0x4b:0x4d]) or any(x != 0x40 for x in p[0x69:0x6b]))


KMAX = 4                                          # baked copies (key ranges) per multisample zone at most
ZONE_BUDGET = 0.3e6                               # and no more than this many bytes of copies (24-bit) per zone


SPAN_KEYS = 12                                     # but a copy serves an octave of keys at most


def kmax_for(n, span=1):
    """Copies one multisample zone (ROM sample n, span keys) may have: KMAX, or as many as ZONE_BUDGET
    holds, and never fewer than one per SPAN_KEYS keys (a copy's filter moves with the transposition:
    a zone spanning octaves with one sample would carry one cutoff over all of them)."""
    size = len(playable(n)[0]) * 3
    k = KMAX if ZONE_BUDGET <= 0 else int(np.clip(ZONE_BUDGET // max(size, 1), 1, KMAX))
    return max(k, int(np.ceil(span / SPAN_KEYS)))
VMAX = 1                                          # velocity bands per key range at most


def key_ranges(hdr, p, n, zlo, zhi, vel, drum=None):
    """Key ranges within one multisample zone (zlo..zhi) one baked copy serves within TOL, each with
    its reference key; the static cutoff's envelope part is taken at the zone's middle key."""
    if drum:
        return [(zlo, zhi, drum['play'])]
    kmid = int(np.clip((zlo + zhi) // 2, max(zlo, 21), min(zhi, 108)))
    e = static_semis(hdr, p, kmid, vel, n, ratio_of(p, kmid)) - base_semis(p, kmid)
    sem = lambda k: base_semis(p, k) + e
    mid = lambda a_, b_: int(np.clip((a_ + b_) // 2, max(a_, 21), min(b_, 108))) if b_ >= 21 and a_ <= 108 else (a_ + b_) // 2
    tol = TOL
    while True:
        out, start = [], zlo
        while start <= zhi:
            end = start
            while end < zhi:
                ref = mid(start, end + 1)
                # the shape (the level the transposition gains or loses comes back on a key-number
                # modulator on the attenuation, tools/sf2/make_rom_sf2.py)
                if max(mismatch(p, n, k, ratio_of(p, k), sem(k), ratio_of(p, ref), sem(ref), both=True)[0] for k in (start, end + 1)) > tol:
                    break
                end += 1
            out.append((start, end, mid(start, end)))
            start = end + 1
        if len(out) <= kmax_for(n, zhi - zlo + 1) or tol > 24:
            return out
        tol *= 1.5


def velocity_bands(hdr, p, n, key, vlo, vhi):
    """[(velocity low, high, static semitones)] at `key`: bands one copy serves within TOL."""
    r = ratio_of(p, key)
    lo, hi = max(vlo, 1), max(vhi, 1)
    if not moves_with_velocity(p) or lo == hi:
        v = int(np.clip(100, lo, hi))
        return [(vlo, vhi, static_semis(hdr, p, key, v, n, r))]
    vs = sorted(set(range(lo, hi + 1, 12)) | {hi})
    s = {v: static_semis(hdr, p, key, v, n, r) for v in vs}
    tol = TOL
    while True:
        out, members = [], [vs[0]]
        for v in vs[1:] + [None]:
            if v is not None:
                ref = float(np.median([s[u] for u in members + [v]]))
                if all(mismatch(p, n, key, r, s[u], r, ref) <= tol for u in members + [v]):
                    members.append(v)
                    continue
            ref = float(np.median([s[u] for u in members]))
            out.append((members[0], members[-1], ref))
            members = [v]
        if len(out) <= VMAX or tol > 24:
            break
        tol *= 1.5
    # the bands cover vlo..vhi: each starts where the previous ends
    bands_ = []
    for i, (a, b, ref) in enumerate(out):
        a2 = vlo if i == 0 else bands_[-1][1] + 1
        b2 = vhi if i == len(out) - 1 else (b + out[i + 1][0]) // 2
        bands_.append((a2, b2, ref))
    return bands_


SKIP_DB = 0.5        # a filter changing its tone by less (90th percentile over keys and velocities) stays unbaked
STATIC_DB = 1.0      # a static copy leaving more than this for a moving cutoff: dynamic / averaged copy


def plan(hdr, parts, i, drum=None):
    """How partial i (filter type 1, 2 or 4, which SoundFont lacks) is played: 'skip' (unfiltered: its
    filter changes the tone by less than SKIP_DB), 'avg' (an LFO sweeps its cutoff by more than 50
    cents and a single cutoff would leave more than STATIC_DB: the copy has the note's mean response),
    'dyn' (the TVF envelope moves the cutoff and a single cutoff would leave more than STATIC_DB: the
    envelope is baked into the copy), else 'bake' (one cutoff)."""
    p = parts[i]
    e_none, e_stat = significance(hdr, parts, i, drum)
    if e_none < SKIP_DB:
        return 'skip'
    if lfo_cents(hdr, p) > 50 and e_stat > STATIC_DB:
        return 'avg'
    return 'dyn' if env_moves(p) and e_stat > STATIC_DB else 'bake'


LEVEL_SPAN_DB = 12.0          # the level correction across a key range at most


def level_slope(p, n, klo, khi, ref, sem_of):
    """dB per key the baked copy (made for `ref`) is off in level across klo..khi (the level part of
    the transposition mismatch; least squares over the range's keys), for a key-number modulator on
    the attenuation; at most LEVEL_SPAN_DB over the range."""
    if khi <= klo:
        return 0.0
    ks = sorted(set(range(klo, khi + 1, max(1, (khi - klo) // 8))) | {khi, ref})
    lv = []
    for k in ks:
        try:
            lv.append(mismatch(p, n, k, ratio_of(p, k), sem_of(k), ratio_of(p, ref), sem_of(ref), both=True)[1])
        except (TypeError, StopIteration, KeyError, IndexError):
            return 0.0
    slope = float(np.polyfit(ks, lv, 1)[0])
    return float(np.clip(slope, -LEVEL_SPAN_DB / (khi - klo), LEVEL_SPAN_DB / (khi - klo)))


# ---- how much a partial's filter matters in its tone ------------------------------------------
WINS = ((0.0, 0.5), (0.05, 0.3), (0.3, 1.5))        # the evaluation's level window, attack and body windows


def _partial_bands(hdr, p, key, vel, how):
    """1/3-octave band power of one partial at (key, vel) in each of WINS (model): TVA^2 x the
    sample's energy x its content x the filter. how: 'true', 'none' (no filter), or ('static', semis)."""
    import make_rom_sf2 as B
    ms = int.from_bytes(p[2:4], 'big')
    z = M.zone(ms, M.zone_key(p, key))
    n = z['sample']
    if n >= M.rom().sample_count:
        return None
    ratio = ratio_of(p, key)
    spec = out_content(n, ratio)
    amp0 = M.amp_register(hdr, p, key, 127, env_level=127) * 10 ** (B.velocity_db(p, vel) / 20)
    a2 = (amp0 * M.envelope_curve(M.tva_envelope(p, key, vel), TS, np.inf)) ** 2 * energy(n, TS * ratio)
    ft = p[0x31]
    if ft in BAKED:
        mode, q = MODE[ft], damping(p)
        if how == 'none':
            h2 = np.ones((len(TS), len(G24)))
        else:
            s = np.full(len(TS), how[1]) if isinstance(how, tuple) else base_semis(p, key) + env_semis(p, key, vel, TS)
            h2 = H2(mode, coef(cutoff_reg(p, s)), q, G24)
    elif ft == 3:
        h2 = np.ones((len(TS), len(G24)))
    else:
        res = p[0x30] if ft != 6 else 128
        regs = B.xp_cutoff(M.cutoff_register(p, key) + np.interp(TS, B.T_GRID, B.tvf_env(p, key, vel)[0]) * M.UNITS,
                           B.cutoff_limit(min(res, 127)))
        dm = [2.0 if ft == 6 else B.damping(res, r_) for r_ in regs]
        h2 = np.array([np.abs(H(0, float(coef(r_)), d_, G24)) ** 2 for r_, d_ in zip(regs, dm)])
    out = []
    for w0, w1 in WINS:
        m = (TS >= w0) & (TS < w1)
        out.append(BANDM @ ((a2[m, None] * h2[m]).sum(axis=0) * spec))
    return out


def _mix_err(bt, bb):
    """(shape RMS, level) dB of band powers bb against bt."""
    if bt.sum() <= 0 or bb.sum() <= 0:
        return 0.0, 0.0
    tdb, bdb = 10 * np.log10(bt + 1e-30), 10 * np.log10(bb + 1e-30)
    m = (tdb > tdb.max() - 30) | (bdb > bdb.max() - 30)
    d = (bdb - tdb)[m]
    return float(np.sqrt(((d - d.mean()) ** 2).mean())), float(10 * np.log10(bb.sum() / bt.sum()))


def significance(hdr, parts, i, drum=None):
    """(90th percentile over a grid of keys and velocities of the tone's error with partial i
    unfiltered, the same with it at the best static cutoff): max over the attack and body windows of
    hypot(shape, level), dB, the whole tone (all sounding partials) judged."""
    p = parts[i]
    keys = [drum['play']] if drum else list(range(24, 97, 12))
    vels = [v for v in (40, 80, 100, 127) if p[0x4f] <= v <= p[0x51]] or [int(np.clip(100, p[0x4f], p[0x51]))]
    e_none, e_stat = [], []
    for key in keys:
        for vel in vels:
            snd = [j for j, q in enumerate(parts) if q[0x4f] <= vel <= q[0x51]]
            try:
                bands_ = {j: _partial_bands(hdr, parts[j], key, vel, 'true') for j in snd}
                if bands_.get(i) is None:
                    continue
                none = _partial_bands(hdr, p, key, vel, 'none')
                n = M.zone(int.from_bytes(p[2:4], 'big'), M.zone_key(p, key))['sample']
                stat = _partial_bands(hdr, p, key, vel, ('static', static_semis(hdr, p, key, vel, n, ratio_of(p, key))))
            except (TypeError, StopIteration, KeyError, IndexError, ValueError):
                continue
            tot = [sum(b[w] for b in bands_.values() if b is not None) for w in range(len(WINS))]
            en, es = 0.0, 0.0
            for w in range(len(WINS)):
                other = tot[w] - bands_[i][w]
                sh, lv = _mix_err(tot[w], other + none[w])
                en = max(en, float(np.hypot(sh, lv)))
                sh, lv = _mix_err(tot[w], other + stat[w])
                es = max(es, float(np.hypot(sh, lv)))
            e_none.append(en)
            e_stat.append(es)
    if not e_none:
        return 0.0, 0.0
    return float(np.percentile(e_none, 90)), float(np.percentile(e_stat, 90))


# ---- dynamic bakes: the moving cutoff baked into the copy -------------------------------------
# When the TVF envelope moves the cutoff, the copy is the XP's own filter output while the key is
# held at the range's key and velocity: the sample resampled to the output rate at the zone's
# playback ratio, run through the SVF with the firmware's cutoff per 10 ms tick, and brought back to
# the sample's rate. A loop then starts once the envelope has settled, holding the steady state at the
# cutoff the envelope ends at (the XP's steady state there). What the TVA does is left to the volume
# envelope as for every zone.
DYN_MAX_LEAD = 1.5                                                  # s of envelope baked ahead of the loop at most


def _svf_run(x, fs, mode, q):
    """The XP SVF over x (32 kHz) with a coefficient per sample fs."""
    lp = bp = 0.0
    out = np.empty(len(x))
    xs = x.tolist()
    fl = fs.tolist()
    if mode == 2:
        for i, v in enumerate(xs):
            f = fl[i]
            lp = lp + f * bp
            hp = v - lp - q * bp
            bp = bp + f * hp
            out[i] = hp
    elif mode == 1:
        for i, v in enumerate(xs):
            f = fl[i]
            lp = lp + f * bp
            hp = v - lp - q * bp
            bp = bp + f * hp
            out[i] = bp
    else:
        for i, v in enumerate(xs):
            f = fl[i]
            lp = lp + f * bp
            hp = v - lp - q * bp
            bp = bp + f * hp
            out[i] = hp - lp
    return out


def _resample(x, ratio):
    """x (32 kHz) played at `ratio` (output samples at 32 kHz): polyphase, rational approximation."""
    from fractions import Fraction
    from scipy.signal import resample_poly
    fr = Fraction(ratio).limit_denominator(1000)
    return resample_poly(x, fr.denominator, fr.numerator)


def dyn_key(p, n, key, vel, ratio):
    """Sample key of a dynamic bake: ('dyn', n, partial bytes hex, key, velocity, ratio cents / 5, e)."""
    rc = int(round(1200 * np.log2(ratio) / 5))
    k = ('dyn', int(n), bytes(p).hex(), int(key), int(vel), rc)
    if k not in _COPY:
        y, loop = dyn_data(k)
        pk = float(np.abs(y).max()) if len(y) else 0.0
        _COPY[k] = max(0, int(np.ceil(np.log2(pk / 0.9)))) if pk > 0.9 else 0
    return k + (_COPY[k],)


def dyn_data(k):
    k = k[:6]
    if k not in _DATA:
        _, n, ph, key, vel, rc = k
        p = bytes.fromhex(ph)
        import make_rom_sf2 as B
        mode, q = MODE[p[0x31]], damping(p)
        ratio = 2 ** (rc * 5 / 1200)
        x, loop = playable(n)
        x = np.asarray(x, float)
        segs = B.tvf_segments(p, key, vel)
        settle = sum(d for d, _ in segs[:4]) + 0.05
        tv = M.envelope_curve(M.tva_envelope(p, key, vel), B.T_GRID, np.inf)
        if tv.max() > 0:
            ip = int(np.argmax(tv))
            quiet = np.nonzero(tv[ip:] < tv.max() * 0.1)[0]
            if len(quiet):
                settle = min(settle, B.T_GRID[ip + quiet[0]])
        if loop:
            ls, le = loop
            L = le - ls
            lead_s = min(max(settle, ls / SR / ratio), DYN_MAX_LEAD)     # output seconds before the loop
            m = max(0, int(np.ceil((lead_s * ratio * SR - ls) / L)))
            start = ls + m * L                                             # the new loop start (sample domain)
            need = start + L + 4096
            reps = -(-(need - le) // L) + 1 if need > le else 0
            xu = np.concatenate([x[:le]] + [x[ls:le]] * reps)[:need]
        else:
            xu = x
        xo = _resample(xu, ratio)
        t = np.arange(len(xo)) / SR
        tick = np.floor(t / 0.01) * 0.01
        s = base_semis(p, key) + env_semis(p, key, vel, tick)
        yo = _svf_run(xo, coef(cutoff_reg(p, s)), mode, q)
        ys = _resample(yo, 1 / ratio)[:len(xu)]
        if len(ys) < len(xu):
            ys = np.concatenate([ys, np.zeros(len(xu) - len(ys))])
        if not loop:
            _DATA.clear()
            _DATA[k] = (ys, None)
            return _DATA[k]
        # the loop: the steady state at the cutoff the envelope has reached at its start, rotated to
        # continue the simulation there (a short crossfade takes out what has not settled)
        s_end = base_semis(p, key) + float(env_semis(p, key, vel, np.array([start / SR / ratio]))[0])
        cyc = x[ls:le]
        f = float(coef(cutoff_reg(p, s_end)))
        steady = np.fft.irfft(np.fft.rfft(cyc) * H(mode, f, q, np.fft.rfftfreq(L, 1 / SR) * ratio), L)
        steady = np.roll(steady, -((start - ls) % L))
        xf = min(256, L, start)
        w = np.linspace(0, 1, xf)
        head = ys[:start].copy()
        if xf:
            tail_steady = np.roll(steady, xf)[:xf]            # the steady signal just before the loop start
            head[start - xf:] = head[start - xf:] * (1 - w) + tail_steady * w
        y = np.concatenate([head, steady])
        _DATA.clear()
        _DATA[k] = (y, (start, start + L))
    return _DATA[k]


def env_moves(p, key=60, vel=100):
    """Whether the TVF envelope moves the cutoff by more than half a semitone while the note is loud
    (the copy is then a dynamic bake)."""
    if not p[0x38]:
        return False
    amp = M.envelope_curve(M.tva_envelope(p, key, vel), TS, np.inf)
    env = env_semis(p, key, vel, TS)
    loud = amp >= amp.max() * 0.03 if amp.max() > 0 else np.ones_like(amp, bool)
    return float(np.ptp(env[loud])) > 0.5


# ---- averaged bakes: an LFO sweeping the cutoff ------------------------------------------------
# A SoundFont cannot sweep a high-pass or band-pass; what it can keep is the spectrum the note has on
# average. The copy is filtered (zero phase) with the loudness-weighted mean power response of the
# cutoffs the note visits (TVF envelope and the LFOs, which SoundFont has no filter-type-independent
# form for), sqrt(mean |H|^2), rather than with one cutoff (a resonant band-pass swept over octaves
# averages to a broad hump no single band-pass has).
AVG_F = np.geomspace(5.0, 16000.0, 1600)


def avg_response(hdr, p, key, vel, n, ratio):
    """Mean |H|^2 (output frequency AVG_F) over the note: TS weighted by TVA^2 x the sample's energy,
    each LFO at PH phases."""
    mode, q = MODE[p[0x31]], damping(p)
    base = base_semis(p, key)
    env = env_semis(p, key, vel, TS)
    lfo = lfo_cents(hdr, p) / 100
    amp = M.envelope_curve(M.tva_envelope(p, key, vel), TS, np.inf)
    w = amp ** 2 * energy(n, TS * ratio) + 1e-30
    s = (base + env)[:, None] + lfo * PH[None, :]
    wt = np.repeat(w, len(PH)) / (w.sum() * len(PH))
    regs = cutoff_reg(p, s.ravel())
    ur, inv = np.unique(np.round(regs / 16), return_inverse=True)
    wsum = np.bincount(inv, weights=wt, minlength=len(ur))
    return wsum @ H2(mode, coef(ur * 16), q, AVG_F)


def avg_key(hdr, p, n, key, vel, ratio):
    rc = int(round(1200 * np.log2(ratio) / 5))
    k = ('avg', int(n), bytes(hdr).hex(), bytes(p).hex(), int(key), int(vel), rc)
    if k not in _COPY:
        y, loop = avg_data(k)
        pk = float(np.abs(y).max()) if len(y) else 0.0
        _COPY[k] = max(0, int(np.ceil(np.log2(pk / 0.9)))) if pk > 0.9 else 0
    return k + (_COPY[k],)


def avg_data(k):
    k = k[:7]
    if k not in _DATA:
        _, n, hh, ph, key, vel, rc = k
        hdr, p = bytes.fromhex(hh), bytes.fromhex(ph)
        ratio = 2 ** (rc * 5 / 1200)
        P = avg_response(hdr, p, key, vel, n, ratio)
        amp = np.sqrt(np.maximum(P, 0))
        resp = lambda nu: np.interp(np.log(np.maximum(np.asarray(nu, float) * ratio, 1e-3)), np.log(AVG_F), amp) + 0j
        x, loop = playable(n)
        x = np.asarray(x, float)
        if not loop:
            y, lp = _linear(x, resp), None
        else:
            ls, le = loop
            L = le - ls
            cyc = x[ls:le]
            steady = np.fft.irfft(np.fft.rfft(cyc) * resp(np.fft.rfftfreq(L, 1 / SR)), L)
            head = _linear(np.concatenate([x[:le]] + [cyc] * (-(-8192 // max(L, 1)) + 1)), resp)[:ls]
            y, lp = np.concatenate([head, steady]), (ls, le)
        _DATA.clear()
        _DATA[k] = (y, lp)
    return _DATA[k]
