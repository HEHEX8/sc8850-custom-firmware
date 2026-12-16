#!/usr/bin/env python3
"""A SoundFont of the SC-8850 built from its ROMs alone: the wave ROM's samples (tools/sc8850_wave.py)
played by instrument zones whose parameters come from the tone data through the decoded firmware
model (tools/sc8850_model.py). Nothing is recorded or fitted to the module's sound; where a
SoundFont cannot express a feature (multi-stage envelopes, TVF types other than low-pass,
sample-and-hold LFOs...) the nearest SoundFont form is fitted to the model's own curve.

    local/venv/bin/python tools/make_rom_sf2.py --out local/SC-8850_ROM_GM.sf2 --programs 0-127

One zone per ROM multisample zone and partial, parameters taken at the zone's centre key; what
changes inside a zone (filter keyfollow, level bias) rides on key-number modulators.
"""
import argparse
import json
import os
import struct
import sys
import tempfile

# The fits are many small matrix products run in parallel processes: one BLAS thread each
# (OpenBLAS would otherwise start a thread per CPU in every worker and they fight for the cores).
for _v in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'VECLIB_MAXIMUM_THREADS'):
    os.environ.setdefault(_v, '1')
import numpy as np
import scipy.optimize  # noqa: E402,F401  (imported here: no import inside a job reads library files late)
import scipy.signal  # noqa: E402,F401
import fractions  # noqa: E402,F401

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_model as M  # noqa: E402  (第 2 版: ファームの命令から写した模型、tools/sf2/v2/fw_model.py)
import fw_env as FE  # noqa: E402
import sc8850_wave as W  # noqa: E402
import sc8850_tone_decode as D  # noqa: E402
import xp_probe as X  # noqa: E402
import nonlp as NL  # noqa: E402
from make_sf2 import SampleStore, write_sf2  # noqa: E402
from make_sf2 import TAIL_ZEROS, chunk, lst, zstr, name20  # noqa: E402
import itrace  # noqa: E402
import imemo  # noqa: E402

# tools/nonlp.py imports this module back: run as a script, it is that same module
sys.modules.setdefault('make_rom_sf2', sys.modules[__name__])

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
DEFS = M.DEFS

# ---- preloaded inputs (SPEC 2.2 c): every file a job depends on is read here, once per process, into a
# module global (value-hashed in the traces); no job opens a file -------------------------------------
_ROM_D = D.rom()                                    # the data ROM, read once (it was reread 2 MB per job)
ROM_MAP = json.load(open(D.MAP))                    # local/rom_8850map.json


def _all_maps():
    """第 2 版: 全マップ (LSB 1 = SC-55、2 = SC-88、3 = SC-88Pro、4 = SC-8850、CM-64 の MSB 126/127 を含む) の音色を
    v7 の rom_8850map.json と同じ形で (sc8850_maps_all.json の rom_tone から)。8850 マップは v7 の一覧の音色はその記録を使い、
    足りない分 (CM-64) を足す。パーシャルは D.live_partials がプログラム表から引く (4 パーシャル音色はそちらで決まる)。"""
    path = None
    for c in (os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'local', 'definitions', 'sc8850_maps_all.json'),
              os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'local', 'definitions', 'sc8850_maps_all.json')):
        if os.path.exists(c):
            path = c
            break
    if path is None:
        return ROM_MAP
    have = {(t['lsb'], t['msb'], t['program']) for t in ROM_MAP}
    out = list(ROM_MAP)
    for m, lst in json.load(open(path))['maps'].items():
        for t in lst:
            key = (int(m), t['msb'], t['program'] - 1)
            if key in have:
                continue
            r = t.get('rom_tone') or {}
            out.append({'program': t['program'] - 1, 'msb': t['msb'], 'lsb': int(m), 'name': t['name'],
                        'record': r.get('index', 0), 'records': 2 if r.get('kind') == '4-partial' else 1,
                        'romKind': r.get('kind'), 'partials': []})
            have.add(key)
    return out


ROM_MAP = _all_maps()
M.rom()
M.key_table()
M.time_table()
M.tuning_table(0)
M.time_key_curve(1)
M.vel_curve(0, 64)
M.bias('abias', 0, 0x40, 60)
if M._BIAS is None:
    M._BIAS = M._bias_tables()
W.image()
# the in-process memo of SPEC 2.2 e (pure; results read-only, cleared per job)
M.envelope_curve = itrace.job_memo(M.envelope_curve)
SR = 32000
# generators
G = dict(keynumToModEnvHold=31, keynumToModEnvDecay=32, modLfoToPitch=5, vibLfoToPitch=6, modEnvToPitch=7, initialFilterFc=8, initialFilterQ=9,
         modLfoToFilterFc=10, modEnvToFilterFc=11, modLfoToVolume=13, pan=17, delayModLFO=21,
         freqModLFO=22, delayVibLFO=23, freqVibLFO=24, delayModEnv=25, attackModEnv=26, holdModEnv=27,
         decayModEnv=28, sustainModEnv=29, releaseModEnv=30, delayVolEnv=33, attackVolEnv=34,
         holdVolEnv=35, decayVolEnv=36, sustainVolEnv=37, releaseVolEnv=38, keyRange=43, velRange=44,
         initialAttenuation=48, coarseTune=51, fineTune=52, sampleID=53, sampleModes=54,
         scaleTuning=56, overridingRootKey=58)


def tc(seconds):
    return int(np.clip(round(1200 * np.log2(max(seconds, 0.001))), -12000, 8000))


def hz_cents(hz):
    return 1200 * np.log2(max(hz, 0.001) / 8.176)


# ---- firmware tables (measured once, tone independent) -----------------------------------
_L1 = json.load(open(os.path.join(DEFS, 'lfo1_tables.json')))
LFO1_RATE = np.array(FE.u16s(0x4826, 128), float) * 100 / 65536          # 第 2 版: 表 0x4826 そのもの
_dk = sorted((int(k), v) for k, v in _L1['delay'].items() if v is not None)
LFO1_DELAY = np.array([0.01 * 65536 / max(x, 1) for x in FE.u16s(0x4924, 128)])   # 第 2 版: 65536 / 表 0x4924 刻み
_TVF = json.load(open(os.path.join(DEFS, 'tvf_raw.json')))
# the resonance-64 damping against the cutoff register the firmware writes (tvf_raw.json: cutoff
# byte, register F, damping), indexed by that register (xp_cutoff)
_AUTO_Q = sorted({F: q / 0x20000 for c, F, q in _TVF['cut']}.items())


def damping(res, cutoff_reg):
    """SVF damping of a low-pass TVF at a cutoff register (xp_cutoff): resonance 64 follows the
    firmware's table, any other max(res, 4) / 64."""
    if res == 64:
        return float(np.interp(cutoff_reg, [a for a, _ in _AUTO_Q], [b for _, b in _AUTO_Q]))
    return max(res, 4) / 64


def cutoff_limit(res):
    """The highest cutoff register at resonance `res`: the firmware keeps the SVF stable, f^2 + f q <= 2
    (q the damping there; resonance 64 reaches its table's 1.0 at the top; emulator, diag_hpf)."""
    q = 1.0 if res == 64 else max(res, 4) / 64
    return 0x38000 + 16384 * np.log2(-q + np.sqrt(q * q + 8))


def xp_cutoff(reg, lim):
    """The cutoff register the firmware writes for a TVF position `reg` in the model's linear units
    (M.cutoff_register: 0x2dddc = 440 Hz, M.UNITS a semitone; bias and envelope add there): the SVF
    coefficient tuned exactly, f = 2 sin(pi fc / 32000) (register 0x38000 + 16384 log2(2 f); tvf_raw.json
    measures it to 0.002 semitone, where the linear units run 0.2 semitone high at 3 kHz and more
    above), no lower than 64 semitones under 440 Hz and no higher than `lim` (cutoff_limit)."""
    s = (np.asarray(reg, float) - 0x2dddc) / M.UNITS
    return np.minimum(NL.sin_reg(np.maximum(s, -64.0)), lim)


# LFO1 pitch depth (partial +0x15): bit 7 inverts the LFO (negative depth), the low 7 bits give
# the depth, piecewise linear in cents (tools/xp_probe.py: peak pitch register swing, 0x00-0x7f
# and 0x81-0x8f/0xc0/0xf0 on Harmonica 2; the same at keys 36-84)
_LFO1_PITCH = ([0, 100, 112, 120, 127], [0.0, 99.61, 149.34, 299.78, 597.73])


def lfo1_pitch_cents(x):
    c = FE.u16s(0x4724 + 2 * (x & 0x7f), 1)[0] / 10          # 第 2 版: 表 0x4724 (0.1 cent)
    return -c if x & 0x80 else c


def velocity_db(p, v):
    """Level (dB re velocity 127 on the standard curve) the firmware gives a partial at velocity v.
    The partial sounds for a <= v <= c (range bytes a, b, c, d at 0x4f-0x52). The curve type (+0x4e)
    is applied to v's position in a..c (as a velocity 0..127) and the curve's value then maps
    linearly onto b..d (M.level_velocity); the TVA takes the square. (The curve comes first: for
    curve 0 the order does not matter, for the others it does; measured on the firmware for curves
    1-6 and 9.)"""
    return float(40 * np.log10(max(M.level_velocity(p, v), 0.5) / 127))


vel_curve = M.vel_curve


def sf2_vel_mod(kind):
    """SoundFont modulator source (velocity, positive, unipolar, curve) closest to curve `kind`."""
    x = np.arange(1, 128) / 127
    g = np.array([vel_curve(kind, v) for v in range(1, 128)])
    concave = np.clip(-(40 / 96) * np.log10(np.maximum(1 - x, 1e-9)), 0, 1)
    convex = 1 - np.clip(-(40 / 96) * np.log10(np.maximum(x, 1e-9)), 0, 1)
    shapes = {0x0002: x, 0x0402: concave, 0x0802: convex}
    return min(shapes, key=lambda k: np.mean((shapes[k] - g) ** 2))


# SoundFont velocity sources on initialAttenuation (FluidSynth 2.x), dB of attenuation per cB of
# modulator amount at velocity v: concave negative (the default modulator 0x0502; amount 960 is
# 40 log10(127/v)) and linear negative (0x0102: 1 - v/127). Both are 0 at velocity 127 only.
def _vs_concave(v):
    return (400 / 960) * np.log10(127 / np.asarray(v, float)) / 10


def _vs_linear(v):
    return (1 - np.asarray(v, float) / 127) / 10


def _velocity_fit_range(vs, y, headroom):
    """(attenuation dB at velocity 127, concave amount, linear amount) for levels y (dB) at velocities
    vs: exact at the top velocity, least squares below it, weighted to where the partial is audible
    (above -48 dB) and to velocities from 12 up. The attenuation at velocity 127 goes into
    initialAttenuation, which cannot go below 0: it must stay >= -headroom (dB the zones are below
    full level). Below velocity 127 the sources attenuate at the top velocity too, so a steep fit
    there may be pinned to that limit, or fall back to a constant."""
    if len(vs) < 2 or np.ptp(y) < 0.05:
        return float(-np.mean(y)), 0, 0
    w = np.clip((y + 48) / 12 + 1, 0, 1) * np.clip(vs / 12, 0.1, 1)
    S = np.stack([_vs_concave(vs), _vs_linear(vs)], 1)
    Sa, t = S - S[-1], y[-1] - y
    cands = []
    for cols in ([0], [0, 1]):
        amt = np.zeros(2)
        amt[cols] = np.linalg.lstsq(Sa[:, cols] * w[:, None], t * w, rcond=None)[0]
        cands.append(amt)
    if S[-1].any():                  # pinned to the limit, exact at the top
        for col in (0, 1):
            amt = np.zeros(2)
            amt[col] = (-y[-1] + headroom) / S[-1, col]
            cands.append(amt)
    best = None
    for amt in cands:
        amt = np.clip(np.round(amt), -12000, 12000)
        off = -y[-1] - S[-1] @ amt
        if off < -headroom - 0.05:
            continue
        err = np.sqrt(np.mean(((Sa @ amt - t) * w) ** 2)) + (0.05 if np.count_nonzero(amt) > 1 else 0)
        if best is None or err < best[0]:
            best = (err, amt, off)
    if best is None:                 # a constant level
        return float(-np.average(y, weights=w + 1e-9)), 0, 0
    return float(best[2]), int(best[1][0]), int(best[1][1])


def velocity_fit(p, headroom=0.0, tol=0.75, pieces=4, floor=-40):
    """The partial's level over velocity (velocity_db) as SoundFont velocity zones: [(first velocity,
    last velocity, attenuation dB at velocity 127, concave amount, linear amount)] covering a..c.
    One zone unless the fit misses the firmware by more than `tol` dB somewhere audible (above
    `floor` dB, velocity >= 16); then up to `pieces` zones split at equal level steps (mostly the
    fade-in ranges, b well below a). The standard curve over the whole range is the SoundFont
    default (amount 960) exactly."""
    a, c = p[0x4f], p[0x51]
    if tuple(p[0x4e:0x53]) == (0, 0, 0, 127, 127):
        return [(a, c, 0.0, 960, 0)]
    vs = np.arange(max(a, 1), c + 1, dtype=float)
    y = np.array([velocity_db(p, v) for v in vs])
    best = None
    for k in range(1, pieces + 1):
        lo = max(y.min(), floor)
        cuts = sorted({int(vs[np.argmin(np.abs(y - (y[-1] + (lo - y[-1]) * i / k)))]) for i in range(1, k)})
        edges = [a] + [x for x in cuts if a < x <= c] + [c + 1]
        out, err = [], 0.0
        for s, e in zip(edges[:-1], edges[1:]):
            m = (vs >= s) & (vs < e)
            if not m.any():                      # velocity 0 only
                out.append((s, e - 1, 0.0, 960, 0))
                continue
            off, a1, a2 = _velocity_fit_range(vs[m], y[m], headroom)
            fit = -off - a1 * _vs_concave(vs[m]) - a2 * _vs_linear(vs[m])
            aud = (y[m] > floor) & (vs[m] >= 16)
            if aud.any():
                err = max(err, float(np.max(np.abs(fit - y[m])[aud])))
            out.append((s, e - 1, off, a1, a2))
        if best is None or err < best[0] - 0.25:
            best = (err, out)
        if err <= tol:
            break
    return best[1]


# ---- curves from the model -----------------------------------------------------------------
T_GRID = np.arange(0, 20, 0.01)


# The firmware computes the TVA once per 10 ms tick and the XP ramps the voice's amplitude to each
# target over the next tick (xp_probe: amp destination writes against the chip's amplitude). A rising
# segment's target is the value a tick ahead, so the sound follows the model; a falling one's is the
# value at the tick, so the sound falls one tick late; a note-off takes effect at the next tick,
# 5 ms late on average. (Saw Wave, T1/T3/T5 of 1.5-440 ms: the chip's amplitude follows the written
# targets ramped over a tick within 0.05-0.5 dB rms; the evaluation's release ratio of releases
# under 40 ms to -30 dB was 0.75 without the latency.)
TICK = 0.01
NOTE_OFF_LATENCY = 0.005



def tick_segments(segs):
    """T1-T4 with each segment's end moved to the tick it takes effect at: the firmware steps the envelope
    once per 10 ms tick, so a segment ends at the first tick after its time has run out (TR-909 BD2:
    T1 1.5 ms + T2 52 ms: T2 ends at the 60 ms tick and the fall, a tick late, at 70 ms as on the
    emulator, not 53 ms; the 70 ms kick lost its last, lowest and loudest 15 ms). T1, whose rise is
    ramped a tick ahead, and the release (segs[4], timed from note-off) are left as they are."""
    out, now = [], 0.0
    for i, (dur, target, lin) in enumerate(segs[:4]):
        # T1's rise is ramped a tick ahead and sounds as modelled (TICK above); every later segment starts
        # where the one before ended and runs to the first tick after its own time is up
        end = now + dur if i == 0 or dur <= 0 else np.ceil((now + dur) / TICK - 1e-6) * TICK
        out.append((end - now, target, lin))
        now = end
    return out + list(segs[4:])

@itrace.job_memo
def tva_curve(p, key, vel, off=np.inf, running=False):
    """The TVA over T_GRID as the voice's amplitude follows it: M.envelope_curve, a falling part one
    tick (one T_GRID step) late."""
    # 第 2 版: ファームの段の模型 (0xdea2) を 100 Hz で回し、XP の 10 ms の直線ランプでつないだもの
    return M.envelope_curve(None, T_GRID, off, running, p=p, key=key, vel=vel)


def seg_curve(start, segs, t):
    """Generic multi-segment curve (value units), segments [(dur, target, linear)]."""
    out = np.full_like(t, np.nan)
    now, level = 0.0, start
    for dur, target, lin in segs:
        m = (t >= now) & (t < now + dur) & np.isnan(out)
        x = (t[m] - now) / max(dur, 1e-6)
        out[m] = level + (target - level) * x if lin else target + (level - target) * np.exp(-11.3 * x)
        now, level = now + dur, target
    out[np.isnan(out)] = level
    return out


def env_segments(p, times_at, key, vel, kf14, kf5, v12, v35, c14=0, c5=0, kind='tva'):
    """c14 / c5: time keyfollow key curves of T1-T4 / T5 (TVA: bytes +65 / +66, TVF: +46 / +47 with
    kind 'tvf'; 0 = straight)."""
    # 第 2 版: 長さはファームの整数の計算 (0xae5c / 0xb422 / 0xa2de: TIME 表 x 倍率 2 つ、8 ms 以下は 0)
    segs = []
    for i in range(5):
        b = p[times_at + i]
        kf = M.time_factor_key(kf5, key, c5, True, kind) if i == 4 else M.time_factor_key(kf14, key, c14, False, kind)
        vf = M.time_factor_vel(v12 if i < 2 else v35, vel)
        ms = FE.time_ms(b, 0, int(round(kf * 256)), int(round(vf * 256)))
        segs.append((ms / 1000, bool(b & 0x80)))
    return segs


def time_kf_log2(p, keys, kind='tva'):
    """log2 of the time keyfollow factor (T1-T4, T5) at each key: TVA (curves +65/+66, depth +67/+68) or
    TVF envelope (kind 'tvf': +46/+47, +48/+49)."""
    c14, c5, n14, n5 = (p[0x46], p[0x47], p[0x48], p[0x49]) if kind == 'tvf' else (p[0x65], p[0x66], p[0x67], p[0x68])
    return (np.log2([M.time_factor_key(n14 - 0x40, k, c14, False, kind) for k in keys]),
            np.log2([M.time_factor_key(n5 - 0x40, k, c5, True, kind) for k in keys]))


# 第 2 版: ROMSF2_SIMPLE=1 で鍵域・ベロシティ層の分け方を粗くする (GM1 の簡易版を 1 ファイルに収めるため)
SIMPLE = int(os.environ.get('ROMSF2_SIMPLE') or 0)      # 0 = 通常、1 = 粗く、2 = もっと粗く
SPLIT_AB_DB = (1.0, 3.0, 4.0)[SIMPLE]      # TVA バイアスの差で鍵域を分ける (dB)
SPLIT_FB_ST = (1.0, 3.0, 4.0)[SIMPLE]      # TVF バイアスの差で鍵域を分ける (半音)
PITCH_SPLIT_CENTS = (1.0, 3.0, 5.0)[SIMPLE]
VEL_TOL, VEL_PIECES = ((0.75, 4), (1.5, 2), (2.0, 2))[SIMPLE]
TIME_KF_TOL = (0.03, 0.1, 0.15)[SIMPLE]     # log2: 2 % of an envelope time
TIME_KF_STEP = (0.1, 0.3, 0.4)[SIMPLE]      # log2 per key: a steeper step (a jump of a key curve) gets zones of one key


def time_kf_straight(p, lo, hi):
    """Whether the TVA (and, for a low-pass TVF with an envelope, the TVF) envelope time keyfollow over
    keys lo..hi is a straight line in the key (in log time)."""
    tva, tvf = (p[0x67], p[0x68]) != (0x40, 0x40), (p[0x48], p[0x49]) != (0x40, 0x40) and p[0x38] and p[0x31] in (0, 5, 6)
    if hi <= lo or not (tva or tvf):
        return True
    ks = np.arange(lo, hi + 1)
    for f in (time_kf_log2(p, ks) if tva else ()) + (time_kf_log2(p, ks, 'tvf') if tvf else ()):
        if np.abs(np.diff(f)).max() > TIME_KF_STEP:
            return False
        if len(ks) > 2 and np.ptp(f) > TIME_KF_TOL:
            r = f - np.polyval(np.polyfit(ks, f, 1), ks)
            if np.abs(r).max() > TIME_KF_TOL:
                return False
    return True


def tvf_segments(p, key, vel):
    """TVF envelope segments [(duration s, linear?)] T1-T5 at (key, velocity): the time sensitivity
    (+0x4b, +0x4c) sees the curved velocity (tvf_velocity), the time keyfollow its own key curves
    (+0x46/+0x47, depth +0x48/+0x49)."""
    return env_segments(p, 0x3f, key, tvf_velocity(p, vel), p[0x48] - 0x40, p[0x49] - 0x40, p[0x4b] - 0x40, p[0x4c] - 0x40,
                        p[0x46], p[0x47], 'tvf')


def tvf_env(p, key, vel):
    """TVF envelope offset (semitones) over T_GRID while held, plus (release duration, final offset)."""
    D_ = p[0x38]
    vf = tvf_depth_factor(p, vel)
    # offset L (1..127) x depth D: (L - 64) / 63 x D semitones (emulator, ROM-patched constant
    # envelopes, D 10..127: within 0.46 st; D + 0.5 overstates by up to 0.5 st)
    # 第 2 版: 0xb0d2 (深さ +38・+39 の 8.8、深さの倍率 0xb1b4、表 0x4a50) をそのまま (1/256 半音 → 半音)
    fac_, flag_ = FE.tvf_depth_factor(p, FE.tvf_velocity(int(vel), p))
    lv = [FE.tvf_level(p, L, fac_, flag_) / 256 for L in p[0x3a:0x3f]]
    segs = tvf_segments(p, key, vel)
    # TVF segments are straight lines in semitones whatever the time byte's top bit says
    held = seg_curve(0.0, [(segs[i][0], lv[i], True) for i in range(4)], T_GRID)
    return held, segs[4][0], lv[4], lv, vf


def pitch_env(p, key, vel):
    """Pitch envelope offset (semitones) over T_GRID while held, (release duration, release level):
    from L0 (+0x1b) over T1-T3 to L1-L3, over T4 back to 0 (the held pitch is in tune), and after
    note-off over T5 to L4 (+0x1f); straight lines, level (L - 64) / 63 x depth (+0x18-19, 1/1000
    semitone) (xp_probe: pitch register of Square Wave with its envelope patched, three level/time
    sets; partial_sweep_saw.txt: +0x1f moves the pitch only after note-off)."""
    depth = int.from_bytes(p[0x18:0x1a], 'big', signed=True) / 1000
    lv = [(L - 64) / 63 * depth for L in p[0x1b:0x20]]
    # 第 2 版: 時間 = 0xa2de (補正なし)。ベロシティ感度は全段 +2c (生のベロシティ)、鍵の曲線 +27 はピッチの表 (0x12696e / 0x1269ee)
    segs = env_segments(p, 0x20, key, vel, p[0x29] - 0x40, p[0x2a] - 0x40, p[0x2c] - 0x40, p[0x2c] - 0x40,
                        p[0x27], p[0x27], 'pitch')
    held = seg_curve(lv[0], [(segs[0][0], lv[1], True), (segs[1][0], lv[2], True), (segs[2][0], lv[3], True),
                             (segs[3][0], 0.0, True)], T_GRID)
    return held, segs[4][0], lv[4]


def fit_pitch_env(held, rel_dur, rel_lv, weight):
    """SoundFont modulation envelope for the pitch envelope (pitch_env): b + amount x envelope ~ the held
    curve (cents), over the player's shapes (its convex attack), with the held pitch where the
    firmware's settles (b + amount x sustain = the curve's last value: its sustain level, 0 for most
    tones, e.g. +111 c on Car-Stop, whose L4 is 72) and b, where the frames leave it open, at the
    release level (where the player's release ends). Returns (attack, hold,
    decay (the player's: 100 % per decay time), sustain 0..1, release, amount cents, b cents) or None."""
    if np.ptp(held) < 0.05 and abs(rel_lv) < 0.05:
        return None
    params, U, Rr = _filter_shapes()
    w = weight[FIT_IDX] * FIT_DT
    w = w / max(w.sum(), 1e-12)
    s_ = 100 * float(held[-1])
    y = 100 * held[FIT_IDX] - s_
    # y ~ c0 (U - 1) + c1 R (b = s - c0: the sustain c0 + b is s), a light ridge on b towards the release level
    X0, X1 = U - 1, Rr
    s00, s01, s11 = (X0 * X0) @ w, (X0 * X1) @ w, (X1 * X1) @ w
    r0, r1 = X0 @ (w * y), X1 @ (w * y)
    lam = 1e-4
    s00r, r0r = s00 + lam, r0 + lam * (s_ - 100 * rel_lv)
    det = np.maximum(s00r * s11 - s01 * s01, 1e-18)
    c0 = (r0r * s11 - r1 * s01) / det
    c1 = (r1 * s00r - r0r * s01) / det
    # the sustain is c0 / (c0 + c1), 0..1: c0 and c1 of one sign, else the better single term
    bad = c0 * c1 < 0
    c0a, c1a = r0r / np.maximum(s00r, 1e-18), r1 / np.maximum(s11, 1e-18)
    yy = (w * y * y).sum()
    e_full = yy - 2 * (c0 * r0 + c1 * r1) + c0 * c0 * s00 + 2 * c0 * c1 * s01 + c1 * c1 * s11
    e0 = yy - 2 * c0a * r0 + c0a * c0a * s00
    e1 = yy - 2 * c1a * r1 + c1a * c1a * s11
    use0 = bad & (e0 <= e1)
    use1 = bad & (e1 < e0)
    c0 = np.where(use0, c0a, np.where(use1, 0.0, c0))
    c1 = np.where(use0, 0.0, np.where(use1, c1a, c1))
    err = np.where(use0, e0, np.where(use1, e1, e_full))
    i = int(np.argmin(err))
    A = float(c0[i] + c1[i])
    if abs(A) < 1:
        return None
    att, hold, dec = params[i]
    sus = float(np.clip(c0[i] / A, 0, 1))
    b = s_ - float(c0[i])
    # the release: from the sustain back to b, at the XP's rate over T5
    rel = rel_dur / max(sus, 1e-3) if sus > 1e-3 else 0.001
    return att, hold, dec / max(1 - sus, 1e-3), sus, rel, A, b


# ---- SoundFont envelope fits -----------------------------------------------------------------
ATT = np.geomspace(0.001, 20, 48)
DEC = np.geomspace(0.01, 100, 60)
# envelope fits are judged on T_GRID at full resolution for the first 0.5 s (attacks) and every
# 40 ms after, each point weighted by the time it stands for (same error integral, 1/4 the work)
FIT_SPAN = 4.0          # s: fit_vol_env judges the first seconds after the peak at full weight ...
FIT_TAIL = 0.02         # ... and the rest at this weight
FIT_IDX = np.r_[np.arange(0, 50), np.arange(50, len(T_GRID), 4)]
FIT_DT = np.diff(np.r_[T_GRID[FIT_IDX], T_GRID[-1] + 0.01])


@imemo.traced('fit_vol_env', key=lambda amp, t1=None: (amp, t1), l1='job')
@itrace.job_memo
def fit_vol_env(amp, t1=None):
    """SoundFont volume envelope (attack, hold, decay, sustain dB) closest to an amplitude curve
    (the model's, normalised to its peak), judged in dB over 60 dB. t1: the model's T1 (s), the
    attack where the curve peaks within its first step (T_GRID's 10 ms; the chip reaches a T1 of a
    few ms as fast: xp_probe, Saw Wave T1 1.5 ms at full level within 4 ms): a 10 ms ramp there takes
    a short hit's first milliseconds (Castanets -10 dB, its click is over in 30 ms)."""
    peak = amp.max()
    if peak <= 0:
        return 0.001, 0.001, 0.001, 96.0
    a = amp / peak
    ip = int(np.argmax(a >= 0.999))
    attack = max(T_GRID[ip], 0.001)
    if ip <= 1 and t1 is not None:
        attack = float(np.clip(t1, 0.001, T_GRID[ip] if ip else 0.001))
    if ip > 1:
        # the linear SoundFont attack that best follows the model's rise (dB, above -40 dB)
        rise_t, rise = T_GRID[:ip + 1], a[:ip + 1]
        best = None
        for at in np.geomspace(0.001, T_GRID[ip], 40):
            lin = np.minimum(rise_t / at, 1.0)
            m = rise > 0.01
            e = np.mean((20 * np.log10(np.maximum(lin[m], 1e-3)) - 20 * np.log10(rise[m])) ** 2)
            if best is None or e < best[0]:
                best = (e, at)
        attack = best[1]
    sel = FIT_IDX[FIT_IDX >= ip]
    y = np.maximum(20 * np.log10(np.maximum(a[sel], 1e-5)), -60)
    t = T_GRID[sel] - T_GRID[ip]
    # weight each point by the time it stands for, nearly only over the first seconds: notes are rarely
    # held much longer, and a slow T4 tail (e.g. Acoustic Bs.: -26 dB after T3, then 13 s to silence)
    # would otherwise outweigh the audible start and pull the decay 2-3x too slow
    wt = FIT_DT[FIT_IDX >= ip] * np.where(T_GRID[FIT_IDX[FIT_IDX >= ip]] - T_GRID[ip] < FIT_SPAN, 1.0, FIT_TAIL)
    wt = wt / wt.sum()
    holds = np.array([0.0, 0.02, 0.05, 0.1, 0.2, 0.4, 0.8, 1.6])
    sus = np.arange(0, 61, 1.5)
    # curves[h, d, t]
    lin = -np.maximum(t[None, None, :] - holds[:, None, None], 0) * (96 / DEC)[None, :, None]
    best = None
    for si, sv in enumerate(sus):
        c = np.maximum(np.maximum(lin, -sv), -60)
        e = ((c - y) ** 2) @ wt
        i = np.unravel_index(np.argmin(e), e.shape)
        if best is None or e[i] < best[0]:
            best = (e[i], holds[i[0]], DEC[i[1]], sv)
    _, hold, dec, sv = best
    # refine off the grid (the same weighted dB error)
    from scipy.optimize import minimize

    def err(x):
        h_, d_, s_ = np.exp(x[0]) - 1e-3, np.exp(x[1]), float(np.clip(x[2], 0, 60))
        c = np.maximum(np.maximum(-np.maximum(t - max(h_, 0.0), 0) * (96 / d_), -s_), -60)
        return float(((c - y) ** 2) @ wt)

    x0 = np.array([np.log(hold + 1e-3), np.log(dec), sv])
    r = minimize(err, x0, method='Nelder-Mead', options={'xatol': 1e-3, 'fatol': 1e-6, 'maxiter': 400})
    if r.fun < best[0]:
        hold, dec, sv = max(float(np.exp(r.x[0]) - 1e-3), 0.0), float(np.exp(r.x[1])), float(np.clip(r.x[2], 0, 60))
    # the fit is judged over 60 dB: an envelope that ends in silence (its sustain level 0) is not left
    # sustaining 60 dB down (audible where the firmware's voice is silent, e.g. a reverse cymbal cut by
    # its T3): 100 dB, the player's silence, at the same rate
    if a[-1] < 1e-4 and sv >= 58.5:
        sv = 100.0
    # hold and decay were fitted from the model's peak (T_GRID[ip]); the SoundFont's hold starts when
    # its attack ends, which the rise fit may put earlier (a slow exponential attack is within 0.01 dB
    # of its peak long before it reaches it): that stretch holds the peak too
    return attack, hold + max(T_GRID[ip] - attack, 0.0), dec, sv


def fit_release(p, key, vel, running=False):
    """SoundFont release time: the model's release (T5 from the sustain level) matched at -30 dB. With
    a running release (M.release_runs) the T1-T4 envelope keeps decaying under it: its dB slope in
    the middle of T3 (where a held note is released) adds to the release's."""
    dur, lin = env_segments(p, 0x5e, key, M.level_velocity(p, vel), p[0x67] - 0x40, p[0x68] - 0x40, p[0x69] - 0x40, p[0x6a] - 0x40,
                             p[0x65], p[0x66])[4]
    if lin:
        t30 = dur * (1 - 10 ** (-30 / 20))
    else:
        t30 = 30 / (8.686 * 11.3 / max(dur, 1e-4))
    if running:
        segs = M.tva_envelope(p, key, vel)
        t3 = segs[0][0] + segs[1][0]
        a, b = t3 + 0.25 * segs[2][0], t3 + 0.5 * segs[2][0]
        g = np.array([a, b])
        y = 20 * np.log10(np.maximum(M.envelope_curve(segs, g, np.inf), 1e-6))
        held = max((y[0] - y[1]) / max(b - a, 1e-6), 0.0)            # dB/s the held envelope falls
        t30 = 30 / (30 / t30 + held)
    # the release starts at the next tick (tva_curve)
    t30 += NOTE_OFF_LATENCY
    return max(t30 * 96 / 30, 0.001)


_SHAPES = None


@itrace.trace_memo
def _mod_shapes():
    """SoundFont modulation-envelope bases on T_GRID for every (attack, hold, decay): the part that
    reaches the sustain (rises over the attack, then stays) and the part that decays away."""
    global _SHAPES
    if _SHAPES is None:
        att, dec, hold = np.meshgrid(ATT[::3], DEC[::2], np.array([0.0, 0.05, 0.1, 0.2, 0.3, 0.5, 0.8, 1.2]), indexing='ij')
        att, dec, hold = att.ravel()[:, None], dec.ravel()[:, None], hold.ravel()[:, None]
        t = T_GRID[FIT_IDX][None, :]
        rise = np.minimum(t / att, 1.0)
        ramp = np.where(t < att, rise, np.where(t < att + hold, 1.0, np.maximum(1 - (t - att - hold) / dec, 0.0)))
        params = list(zip(att[:, 0], hold[:, 0], dec[:, 0]))
        _SHAPES = (params, rise, ramp)
    return _SHAPES


def fit_mod_env(o, rel_dur, rel_level, zero_base=True, weight=None):
    """SoundFont modulation envelope for an offset curve o(t) (semitones), relative to the zone's
    cutoff (the envelope starts from 0): o ~ A*(sus*rise + (1-sus)*ramp). Solved per (attack, hold,
    decay) as weighted least squares on the two bases; returns (attack, hold, decay, sustain 0..1,
    release, amount cents, 0)."""
    o = np.nan_to_num(o)
    if np.ptp(o) < 0.05:
        return None
    params, U, Rr = _mod_shapes()
    o = o[FIT_IDX]
    w = (np.ones(len(T_GRID)) if weight is None else weight)[FIT_IDX] * FIT_DT
    uu = (U * U) @ w
    rr = (Rr * Rr) @ w
    ur = (U * Rr) @ w
    uo = U @ (w * o)
    ro = Rr @ (w * o)
    det = np.maximum(uu * rr - ur * ur, 1e-12)
    c0 = (uo * rr - ro * ur) / det          # A * sus
    c1 = (ro * uu - uo * ur) / det          # A * (1 - sus)
    A = c0 + c1
    sus = np.clip(np.where(np.abs(A) > 1e-9, c0 / np.where(np.abs(A) > 1e-9, A, 1), 0), 0, 1)
    fit = (A * sus)[:, None] * U + (A * (1 - sus))[:, None] * Rr
    err = (((fit - o[None, :]) ** 2) * w[None, :]).sum(axis=1)
    i = int(np.argmin(err))
    att, hold, dec = params[i]
    return att, hold, dec, float(sus[i]), max(rel_dur, 0.001), float(A[i]) * 100, 0.0


# ---- tones -----------------------------------------------------------------------------------
def tone_bytes(d, tone):
    parts = [a for a in D.live_partials(d, tone) if d[a + 2:a + 4] != b'\xff\xff']
    return D.tone_header(d, tone), [d[a:a + 0x6e] for a in parts]


def _retime(x, L, cents):
    """x with its first L samples (the part before the loop) resampled so that, played at the pitch
    of the loop, they sound `cents` lower (as the firmware plays them before it adds the loop's fine
    pitch): windowed-sinc interpolation over the whole signal; returns (data, new length of that part)."""
    ratio = 2.0 ** (-cents / 1200)                   # original samples per stored sample
    Ln = max(int(round(L / ratio)), 1)
    pos = np.arange(Ln) * ratio
    half = 16
    base = np.floor(pos).astype(int)
    out = np.zeros(Ln)
    for o in range(-half + 1, half + 1):
        idx = base + o
        dx = pos - idx
        w = np.sinc(dx) * (0.5 + 0.5 * np.cos(np.pi * np.clip(dx / half, -1, 1)))
        out += np.where((idx >= 0) & (idx < len(x)), x[np.clip(idx, 0, len(x) - 1)], 0.0) * w
    return np.concatenate([out, x[L:]]), Ln


_SIG = {}


@itrace.trace_memo
def rom_signal(n):
    """(x, loop, retuned) of ROM sample n: the XP's playable signal (tools/sc8850_wave.py); a looped
    sample whose loop has its own fine pitch (record +14-15, M.loop_fine_units) has the part before
    the loop resampled, so the whole sample can be tuned to the loop (partial_zones: in_loop)."""
    if n not in _SIG:
        rom = M.rom()
        x, loop = W.playable(rom, n)
        lf = M.loop_fine_units(n) * 1200 / 16384 if loop else 0.0
        retuned = bool(loop) and abs(lf) > 0.05
        if retuned:
            s = rom.sample(n)
            L = (s['loop'] - s['start']) & 0xffffff
            if 0 < L <= loop[0]:
                x, Ln = _retime(x, L, lf)
                loop = (loop[0] - L + Ln, loop[1] - L + Ln)
            elif L:
                retuned = False
            # L = 0 (an alternating loop over the whole sample): the voice starts in the loop and the
            # firmware adds the loop's fine pitch from the first tick (xp_probe: Suspense Str, sample
            # 1940, +4.0 cents from note-on), nothing to resample
        if len(_SIG) >= 256:
            _SIG.pop(next(iter(_SIG)))
        _SIG[n] = (x, loop, retuned)
    return _SIG[n]


def xp_prefilter(data, loop):
    """Sample data as the XP's voice interpolator weights it at integer phase: xpLib's
    pcmInterpolation is a cubic B-spline, (711 x[i-1] + 2675 x[i] + 710 x[i+1]) / 4096 at phase 0,
    so above a few kHz (source rate) the module is darker than a SoundFont player's interpolation,
    which passes the samples through. `data` ends with the 8 guard points (a copy of the loop
    start); they are refiltered from the loop so the loop stays seamless."""
    d = np.asarray(data, float)
    f = (711 * np.r_[0.0, d[:-1]] + 2675 * d + 710 * np.r_[d[1:], 0.0]) / 4096
    if loop:
        ls, le = loop
        f[le:] = np.resize(f[ls:le], len(f) - le)
    return f


def sample_data(k):
    """(data, loop, root) of a SoundFont sample: a ROM sample number (rom_signal), a baked copy's key
    (tools/nonlp.py) or a firmware take (TAKE_BAKE: rendered audio, no XP prefilter), 8 points of the loop
    repeated after its end, through xp_prefilter."""
    if isinstance(k, tuple) and k[0] == 'take':
        _, tid, npy, digest, root, scale, looped = k
        y = np.load(os.path.join(TAKE_BAKE_DIR, npy)).astype(float) * scale
        loop = TAKE_LOOPS.get(npy)
        data = np.concatenate([y[:loop[1]], np.resize(y[loop[0]:loop[1]], 8)]) if loop else np.concatenate([y, np.zeros(8)])
        return data, tuple(loop) if loop else None, root
    data, loop, root = NL.sample_data(k)
    return xp_prefilter(data, loop), loop, root


@imemo.traced('sample_data', l1=None)
def sample_entry(k):
    """A SoundFont sample as the file stores it: (name, smpl bytes, sm24 bytes, points, loop start, loop end,
    root, points with the tail): sample_data converted exactly as make_sf2.SampleStore.add converts it."""
    data, loop, root = sample_data(k)
    v = np.clip(np.round(data * (1 << 23)), -(1 << 23), (1 << 23) - 1).astype(np.int32)
    v = np.concatenate([v, np.zeros(TAIL_ZEROS, np.int32)])
    n = len(data)
    ls, le = loop if loop else (max(0, n - 9), n - 1)
    return (NL.sample_name(k), (v >> 8).astype('<i2').tobytes(), (v & 0xFF).astype(np.uint8).tobytes(), int(n), int(ls),
            int(le), int(root), int(len(v)))


def sample_retuned(n):
    """Whether rom_signal(n) retunes the sample to its loop (without decoding it)."""
    return W.loops(M.rom(), n) and abs(M.loop_fine_units(n) * 1200 / 16384) > 0.05


class Samples:
    def __init__(self, tmp):
        self.store = SampleStore(tmp)
        self.ids = {}
        self.rom = M.rom()

    def get(self, n):
        if n not in self.ids:
            data, loop, root = sample_data(n)
            sid = self.store.add(NL.sample_name(n), data, SR, root, (loop[0], loop[1]) if loop else None, 0, 1)
            self.ids[n] = (sid, loop is not None)
        return self.ids[n]


AMP_REF = M.AMP_FULL
# SoundFont generator defaults: a zone need not carry these
DEFAULTS = {G['pan']: 0, G['initialAttenuation']: 0, G['coarseTune']: 0, G['fineTune']: 0, G['holdVolEnv']: -12000,
            G['attackVolEnv']: -12000, G['decayVolEnv']: -12000, G['sustainVolEnv']: 0, G['releaseVolEnv']: -12000,
            G['holdModEnv']: -12000, G['attackModEnv']: -12000, G['decayModEnv']: -12000, G['sustainModEnv']: 0,
            G['releaseModEnv']: -12000, G['initialFilterFc']: 13500, G['initialFilterQ']: 0, G['sampleModes']: 0,
            G['scaleTuning']: 100, G['modEnvToFilterFc']: 0, G['modEnvToPitch']: 0, G['delayModLFO']: -12000,
            G['freqModLFO']: 0, G['delayVibLFO']: -12000, G['freqVibLFO']: 0}


def _velocity_cut(lists):
    """Velocity zones where several per-velocity choices (each [(first, last velocity, payload)]
    covering the same range) all hold one value: [(first, last, [payload of each list])]."""
    starts = sorted({lo for L in lists for lo, _, _ in L})
    hi_all = max(hi for L in lists for _, hi, _ in L)
    out = []
    for i, lo in enumerate(starts):
        hi = starts[i + 1] - 1 if i + 1 < len(starts) else hi_all
        out.append((lo, hi, [next(pl for a, b, pl in L if a <= lo <= b) for L in lists]))
    return out



VOL_TIMES = (G['attackVolEnv'], G['holdVolEnv'], G['decayVolEnv'], G['releaseVolEnv'])
TWO_STAGE_MIN_DB = 6.0      # a T4 that falls at least this far below T3's level ...
TWO_STAGE_MIN_T4 = 1.0      # ... over at least this long (s) gets a second layer


def two_stage_layers(p, key, vel, env):
    """[({volume envelope generator: value}, extra attenuation cB)] for the two layers of a TVA that
    falls in T3 to a level L and then, slowly, in T4 (e.g. Acoustic Bs.: -26 dB in about 2.5 s, then
    13 s to silence); None when the envelope has no such shape. A SoundFont volume envelope has one
    decay: fitted to both parts it holds the first seconds 10 dB too loud. As the sum of a layer that
    carries L (until T3 ends, then T4's fall) and one that carries the rest (T3's fall to silence),
    each part gets an envelope of its own."""
    segs = tick_segments(M.tva_envelope(p, key, vel))
    lv2, lv3, lv4 = segs[1][1], segs[2][1], segs[3][1]
    if not (1e-4 < lv3 < 0.7 * max(lv2, 1e-6)) or segs[3][0] < TWO_STAGE_MIN_T4:
        return None
    if 20 * np.log10(max(lv4, 1e-6) / lv3) > -TWO_STAGE_MIN_DB:
        return None
    peak = float(env.max())
    if peak <= 0:
        return None
    t3end = segs[0][0] + segs[1][0] + segs[2][0]
    L = lv3                                          # the envelope and the targets are in the same units
    # the slow layer is the envelope capped at L everywhere: T4 only falls from L, and a cap that ended
    # at T3's end would let the one-tick-late fall of tva_curve (the peak held a tick longer) into it
    slow = np.minimum(env, L)
    fast = np.maximum(env - slow, 0.0)
    out = []
    for part in (fast, slow):
        pk = float(part.max())
        if pk <= peak * 1e-4:
            return None
        a, h, dcy, sus = fit_vol_env(part, segs[0][0])
        out.append(({G['attackVolEnv']: tc(a), G['holdVolEnv']: tc(h), G['decayVolEnv']: tc(dcy),
                     G['sustainVolEnv']: int(round(sus * 10))}, -200 * np.log10(pk / peak) / 0.4))      # cB as the players scale it (see att_cb)
    return out



KEY_PAN = 6.28              # +0x6b = 1: SoundFont pan units (0.1 %) per key, 0 at key 60 (the 'w' tones)
KEY_PAN_KEYS = 8 if SIMPLE else 4            # keys per zone for such a partial (one pan per zone: 25 units, about 0.9 dB)


def key_pan(p, key):
    """Pan offset (SoundFont units) of partial byte +0x6b, the key-follow pan of the wide ('w') tones:
    Upright P w, Piano 3w, Vibraphone w, Marimba w, Harpsi.w and the others with the byte at 1 place the
    note from the left (key 23: right - left -6.6 dB) to the right (key 106: +9.0 dB), straight in the
    player's sine pan law (emulator takes of five tones: 6.28 units per key, 0 at key 59.9, within 9
    units). A pan modulator on the key number would carry it too, but not every player follows one."""
    return KEY_PAN * (key - 60) if p[0x6b] else 0.0


def keyoff_release(keyoff, key, vel):
    """SoundFont release (s, to -96 dB) standing in for the tone's key-off partials (+0x00 = 0xff), which a
    SoundFont cannot start at note-off: the time their own TVA (as if held) takes from the start to 30 dB under
    its peak, as a straight dB fall. None without one, or when one does not fall by itself (the organs' key
    clicks: their key-off voice is cut, the hardware release stays short)."""
    out = None
    for kp in keyoff:
        if int.from_bytes(kp[2:4], 'big') == 0xffff:
            continue
        y = 20 * np.log10(np.maximum(tva_curve(kp, key, vel), 1e-9))
        i = int(np.argmax(y))
        below = np.nonzero(y[i:] < y[i] - 30)[0]
        if not len(below):
            return None
        out = max(out or 0.0, float(T_GRID[i + below[0]]) * 96 / 30)
    return out


def cc73_amount(attack):
    """CC73 (attack) -> attack time, linear bipolar: 8800 timecents for an attack of 50 ms or more, more for a
    faster one (the module's attack change does not scale a near-zero time: Piano 1 needs +10200 at 112), at
    most 16000."""
    return int(np.clip(8800 + 900 * np.log2(0.05 / max(attack, 1e-3)), 8800, 16000))


def _cc_src(n, bipolar=True, curve=0, negative=False):
    """SoundFont modulator source: MIDI controller n (curve 0 linear, 2 convex, 3 switch)."""
    return (0x80 | n) | (0x200 if bipolar else 0) | (0x100 if negative else 0) | (curve << 10)


def cc_modulators(hdr, p, gens, mods, fade, lfo2_on_mod):
    """The SC-8850's real-time controllers as SoundFont modulators (appended to `mods`; returns gens with
    the LFO settings they need). Measured on the firmware emulation (register writes, Strings and Piano 1,
    each controller at 0-127 from 64):
    - CC1 (modulation): a pitch LFO at LFO1's rate from note-on, depth linear to 48 cents at 127 (55 here: the
      SoundFont LFO's peak measures about 13 % shallower in the rendered pitch). It goes
      on the LFO that LFO1 does not hold when that one is free (so it starts at once like the module's),
      else on LFO1's.
    - CC71 resonance: the SVF damping falls 1/32 a step (about +6 dB at +16, up to about +24 dB): linear,
      240 cB at the ends.
    - CC72 release / CC73 attack / CC75 decay: fitted in sound, not registers: the envelope time offset that
      brings FluidSynth's level curve closest to the emulation's at each value (FluidSynth's SF2 NRPN, 8 tones:
      Piano 1, Nylon Gt, Violin, Strings, Choir, Brass 1, Flute, Warm Pad; gmcmp/cccal.py). Release: +1200-2400 /
      +3000-4200 / +7200-12600 timecents at 72 / 80 / 96, -7800 at 48 -> linear, 15500 up and 31200 down.
      Attack: +600-1800 / +4200-5400 / +5400-7800 at 80 / 96 / 112 for a slow attack, more for a fast one
      (cc73_amount), -7800 at 48 -> 31200 down. Decay: +1800-3600 at 72-80, -1800 at 48 -> 14000 up, 7200 down. (FluidSynth 2.3.4's bipolar curves, measured through a controller ->
      fine tune modulator (gmcmp/curvetest.py): concave 0.024 / 0.052 / 0.125 / 0.25 / 0.75 at 72 / 80 / 96 / 112
      / 127, convex 0.62 / 0.75 / 0.87 / 0.95 / 1.0: neither follows these, the linear one does.)
    - CC74 cutoff: 95-100 cents a step down; up to the tone's limit: linear, 6400 cents.
    - CC76 vibrato rate: LFO1's rate, about 30 cents a step (5.45 Hz -> 16.3 Hz at 127): linear, 1920.
    - CC77 vibrato depth: LFO1's depth, +2 cents a step above 64 (switch-gated so it only adds); below 64
      it takes the tone's own depth down to 0 at 0 (a negative SoundFont depth would swing again).
    - CC78 vibrato delay: LFO1's delay, about 55 timecents a step: linear, 3500.
    The module's default channel pressure (no effect) and its CC1 replace the SoundFont defaults in the
    instrument's global zone (INST_GLOBAL_MODS). NRPN tone modify (01 08-66) cannot drive a modulator."""
    g = dict(gens)
    lfo = {'vib': (G['freqVibLFO'], G['delayVibLFO'], G['vibLfoToPitch']),
           'mod': (G['freqModLFO'], G['delayModLFO'], G['modLfoToPitch'])}
    h1 = 'vib' if lfo2_on_mod else 'mod'                     # the LFO that carries LFO1 on this partial
    rate = int(round(hz_cents(LFO1_RATE[hdr[5]])))
    delay = tc(LFO1_DELAY[hdr[7]] + (0.5 * 1365.3 / fade if fade else 0.0))
    if lfo[h1][0] not in g:
        gens = gens + [(lfo[h1][0], rate), (lfo[h1][1], delay)]
    hm = 'vib' if not lfo2_on_mod and G['freqVibLFO'] not in g else h1
    if hm != h1:
        gens = gens + [(G['freqVibLFO'], rate), (G['delayVibLFO'], -12000)]
    pk = lambda src, dest, amt, asrc=0: struct.pack('<HHhHH', src, dest, int(amt), asrc, 0)
    aa = cc73_amount(float(M.tva_envelope(p, 60, 100)[0][0]))
    # a controller that acts more strongly one way: linear above 64 (gated by a switch on the same controller)
    # and below 64 (the inverted switch), each with its own amount
    two_sided = lambda n, dest, up, down: (pk(_cc_src(n), dest, up, _cc_src(n, bipolar=False, curve=3)),
                                           pk(_cc_src(n), dest, down, _cc_src(n, bipolar=False, curve=3, negative=True)))
    mods += [pk(_cc_src(1, bipolar=False), lfo[hm][2], 47),       # 第 2 版: 0.3697 cent x 127 (エミュで測定)
             pk(_cc_src(71), G['initialFilterQ'], 240),
             *two_sided(72, G['releaseVolEnv'], 15500, 31200),
             *two_sided(73, G['attackVolEnv'], aa, 31200),
             pk(_cc_src(74), G['initialFilterFc'], 6400),
             *two_sided(75, G['decayVolEnv'], 14000, 7200),
             pk(_cc_src(76), lfo[h1][0], 1920),
             pk(_cc_src(77), lfo[h1][2], 128, _cc_src(77, bipolar=False, curve=3)),
             pk(_cc_src(78), lfo[h1][1], 3500)]
    if hm != h1:
        mods.append(pk(_cc_src(76), lfo[hm][0], 1920))
    depth = dict(gens).get(lfo[h1][2], 0)
    if depth:
        mods.append(pk(_cc_src(77), lfo[h1][2], int(np.clip(depth, -128, 128)), _cc_src(77, bipolar=False, curve=3, negative=True)))
    return gens


def partial_zones(hdr, p, samples, gain_db, drum=None, plan=None, keyoff=()):
    """Instrument zones for one partial: [(generators, velocity amount, extra modulators)].
    drum: {'key': MIDI key, 'play': key the tone is played at, 'db': extra level, 'pan': pan
    offset (SoundFont units), 'excl': exclusive class} for one key of a drum kit. plan: how a
    high-pass / band-pass / peak TVF (types 1, 2, 4) is baked (tools/nonlp.py; None: planned here)."""
    ms = int.from_bytes(p[2:4], 'big')
    if ms == 0xffff:
        return []
    # +0x00: when the voice starts: a TIME-table delay after note-on, or 0xff at note-off (a key-off
    # sound: xp_probe, Nylon Gt.o / Clav.o / Ful Organ: that voice sounds only once the key is
    # released). A SoundFont has no note-off trigger: such a partial is left out (it never sounds at
    # note-on).
    if p[0] == 0xff:
        return []
    start_delay = float(M.time_table()[p[0] & 0x7f]) if p[0] >= 3 else 0.0
    vlo, vhi = p[0x4f], p[0x51]
    if vlo > vhi:
        return []
    kf = (p[0x13] - 0x40) / 10
    ftype = p[0x31]
    running = M.release_runs(hdr)
    out = []
    zones = M.rom().multisample(ms)['zones']
    # a TVF the SoundFont has no filter for (high-pass, band-pass, peak) is baked into copies of the
    # samples (tools/nonlp.py), unless it hardly changes the tone ('skip')
    if ftype in NL.BAKED and plan is None:
        plan = NL.plan(hdr, [p], 0, drum)
    baked = ftype in NL.BAKED and plan != 'skip'
    # the zone each played key reaches (M.zone_key: the keyfollowed key plus the coarse tune), in
    # runs of keys; split where the level or cutoff bias moves by more than 1 dB / 1 semitone, where
    # the envelope time keyfollow leaves a straight line in the key by more than 2 % (the straight
    # part rides on key-number modulators below), or where one baked copy stops serving the keys
    zone_at = [next((z for z in zones if z['lo'] <= M.zone_key(p, k) <= z['hi']), None) for k in range(128)]
    ab = lambda k: M.bias('abias', p[0x54], p[0x55], k)
    fb = lambda k: M.bias('fbias', p[0x32], p[0x33], k)
    ok = lambda z: z is not None and z['sample'] < M.rom().sample_count
    # the playback pitch (cents re the sample's rate) of every key, as the firmware forms it: the
    # tone's tuning table at the effective key (M.pitch_register), tuned to the loop where the
    # sample's loop has its own fine pitch (sample_data resamples the part before it)
    reg = [M.pitch_register(p, k, hdr, in_loop=sample_retuned(z['sample'])) if ok(z) else None for k, z in enumerate(zone_at)]
    cents_at = [1200 * (r - 0x38000) / 16384 if r is not None else None for r in reg]
    # keys whose pitch the firmware holds at the register ceiling: zones of their own, not key-tracked
    capped = [r is not None and r >= M.PITCH_CEIL for r in reg]
    runs, start = [], 0
    for k in range(1, 129):
        if k == 128 or zone_at[k] is not zone_at[start]:
            if ok(zone_at[start]):
                runs.append((zone_at[start], start, k - 1))
            start = k
    ranges = []
    for z, zlo, zhi in runs:
        kr = NL.key_ranges(hdr, p, z['sample'], zlo, zhi, 100) if baked and not drum else None
        ref_of = (lambda k, kr=kr: next(r for a, b, r in kr if a <= k <= b)) if kr else (lambda k: None)
        start = zlo
        for k in range(zlo + 1, zhi + 2):
            if (k > zhi or abs(ab(k) - ab(start)) > SPLIT_AB_DB or (not baked and abs(fb(k) - fb(start)) > SPLIT_FB_ST)
                    or ref_of(k) != ref_of(start) or not time_kf_straight(p, start, k)
                    or (p[0x6b] and k - start >= KEY_PAN_KEYS)):
                ranges.append((z, start, k - 1, ref_of(start)))
                start = k
    fit_key = lambda lo_, hi_: int(np.clip((lo_ + hi_) // 2, max(lo_, 21), min(hi_, 108)))
    if drum:
        r = next((r for r in ranges if r[1] <= drum['play'] <= r[2]), None)
        pieces = [(r, drum['key'], drum['key'], False, drum['play'])] if r else []
    else:
        # the SoundFont's pitch is linear in the key (scaleTuning = keyfollow): within each range, keys
        # held at the register ceiling get a zone of their own, and the rest is split where the tuning
        # table bends away from that line by more than 1 cent over keys 12-115 (a run of keys that all
        # play one pitch, the key held at key 0/127, is not key-tracked). Only the pitch is taken per
        # piece; everything else stays as fitted at the range's centre key.
        def split(lo_, hi_):
            if capped[lo_]:
                return [(lo_, hi_, True)]
            ks = range(max(lo_, 12), min(hi_, 115) + 1)
            c0 = fit_key(lo_, hi_)
            if max((abs(cents_at[k] - (cents_at[c0] + 100 * kf * (k - c0))) for k in ks), default=0.0) <= PITCH_SPLIT_CENTS:
                return [(lo_, hi_, False)]
            if kf and np.ptp(cents_at[lo_:hi_ + 1]) <= PITCH_SPLIT_CENTS:
                return [(lo_, hi_, True)]
            if hi_ == lo_:
                return [(lo_, hi_, False)]
            mid = (lo_ + hi_) // 2
            return split(lo_, mid) + split(mid + 1, hi_)
        pieces = []
        for r in ranges:
            _, lo_, hi_, _ = r
            s0 = lo_
            for k in range(lo_ + 1, hi_ + 2):
                if k == hi_ + 1 or capped[k] != capped[s0]:
                    pieces += [(r, a, b, flat, fit_key(a, b)) for a, b, flat in split(s0, k - 1)]
                    s0 = k
    vel = 100

    def range_key(r):
        return drum['play'] if drum else fit_key(r[1], r[2])

    def level_db(key):
        """Attenuation (dB) of the partial at `key`, velocity 127, before the velocity fit: the SoundFont
        volume envelope peaks at 0 dB, so the level is the one at the TVA envelope's own peak."""
        env = tva_curve(p, key, vel, running=running)
        amp = M.amp_register(hdr, p, key, 127, env_level=127) * max(float(env.max()), 1e-6)
        return -20 * np.log10(max(amp, 1) / AMP_REF) - gain_db + (drum['db'] if drum else 0)

    # the level's velocity curve as velocity zones; the attenuation at velocity 127 may go as far below
    # 0 as every key range allows
    vpieces = velocity_fit(p, tol=VEL_TOL, pieces=VEL_PIECES, headroom=max(0.0, min((level_db(range_key(r)) for r in ranges), default=0.0)))
    common = {}

    def range_part(r):
        """What one key range shares between its pitch pieces (fitted at its centre key): generators,
        modulators, attenuation (cB, velocity 127) and the per-velocity choices (filter, sample)."""
        if id(r) in common:
            return common[id(r)]
        z, klo, khi, ref = r
        key = range_key(r)
        gens = [(G['pan'], int(np.clip(round((p[0x0f] - 64) / 64 * 500 + key_pan(p, key)) + (drum['pan'] if drum else 0),
                                       -500, 500)))]
        att_cb = level_db(key) * 10 / 0.4
        # volume envelope from the model's curve
        env = tva_curve(p, key, vel, running=running)
        a, h, dcy, sus = fit_vol_env(env, M.tva_envelope(p, key, vel)[0][0])
        gens += [(G['attackVolEnv'], tc(a)), (G['holdVolEnv'], tc(h)), (G['decayVolEnv'], tc(dcy)),
                 (G['sustainVolEnv'], int(round(sus * 10))), (G['releaseVolEnv'], tc(max(fit_release(p, key, vel, running), keyoff_release(keyoff, key, vel) or 0.0)))]
        fitted = dict(gens)
        split2 = two_stage_layers(p, key, vel, env)
        mods = []
        # velocity -> envelope times (the firmware's log-linear velocity time sensitivity); the times
        # above are the model's at `vel`, so the offset cancels the modulator (vel / 128 x amount) there
        # (in the velocity the level sees, M.level_velocity: the curve +0x4e and the range; as one
        # SoundFont velocity source shape, vel_shape)
        # T1 and T2 take +0x69, T3-T5 +0x6a: the hold (the model's peak held through T2, e.g. Bodhran,
        # Jngl Crash: T2 97 ms at velocity 127, 115 ms at 100) scales with T1's sensitivity, unless most of
        # the fitted hold is T3 (a slow straight fall from the peak looks held in dB at first, e.g. JzVoice
        # Thum: T1+T2 2 ms, hold 0.25 s, the model's hold 0.15 s at velocity 1 and 0.25 s at 127 with +0x6a)
        segs_v = M.tva_envelope(p, key, vel)
        hold_n = p[0x69] - 0x40 if segs_v[0][0] + segs_v[1][0] >= 0.5 * h else p[0x6a] - 0x40
        vs_ = np.arange(max(vlo, 1), max(vhi, 1) + 1)
        for gen, n in ((G['attackVolEnv'], p[0x69] - 0x40), (G['holdVolEnv'], hold_n), (G['decayVolEnv'], p[0x6a] - 0x40),
                       (G['releaseVolEnv'], p[0x6a] - 0x40)):
            if gen == G['holdVolEnv'] and dict(gens).get(gen, -12000) <= -9000:
                continue                                    # (near) no hold: nothing to scale
            if n and len(vs_) > 1:
                tgt = [-n * (M.level_velocity(p, v) - M.level_velocity(p, vel)) * 0.0031 * 1200 for v in vs_]
                g0, terms = vel_shape(tgt, vs_)
                for src, asrc, m_ in terms:
                    if round(m_):
                        mods.append(struct.pack('<HHhHH', src, gen, int(np.clip(round(m_), -32000, 32000)), asrc, 0))
                gens = [(g, int(round(v + g0)) if g == gen else v) for g, v in gens]
        # time keyfollow inside the zone (TVA +65-68): the times above are the model's at `key`; a
        # bipolar key-number modulator ((key - 64) / 64 x amount) carries the firmware's change across
        # the zone (timecents per key, straight: the ranges are split where it is not)
        if khi > klo and not drum:
            ks = np.arange(klo, khi + 1)
            f14, _ = time_kf_log2(p, ks)
            f5 = np.log2([fit_release(p, k, vel, running) for k in ks])
            for dests, f in (((G['attackVolEnv'], G['holdVolEnv'], G['decayVolEnv']), f14), ((G['releaseVolEnv'],), f5)):
                slope = float(np.polyfit(ks, 1200 * f, 1)[0])
                if abs(slope) * (khi - klo) < 5:
                    continue
                amt = int(np.clip(round(slope * 64), -32000, 32000))
                for gen in dests:
                    gd = dict(gens)
                    if gd.get(gen, DEFAULTS[gen]) <= -11000:        # (near) zero time: nothing to scale
                        continue
                    if gen == G['attackVolEnv'] and M.tva_envelope(p, key, vel)[0][0] < 0.02:
                        continue                                    # instant T1: the fit's 10 ms floor
                    mods.append(struct.pack('<HHhHH', 0x0203, gen, amt, 0, 0))
                    gens = [(g, int(np.clip(v - round(slope * (key - 64)), -12000, 8000)) if g == gen else v) for g, v in gens]
        # filter: a low-pass TVF as the SoundFont filter, per velocity band ([(first, last velocity,
        # (generators, modulators, attenuation cB, sample))]); a baked one as copies of the sample
        fbands = [(vlo, vhi, ([], [], 0.0, z['sample']))]
        if ftype in (0, 5, 6):
            fbands = [(bl, bh, (fg, fm, gdb * 10 / 0.4, z['sample']))
                      for bl, bh, fg, fm, gdb in tvf_bands(p, key, klo, khi, vel, z['sample'], vlo, vhi, hdr)]
        elif baked:
            rk = ref if ref is not None else key
            fbands = []
            for b0, b1, sem in NL.velocity_bands(hdr, p, z['sample'], rk, vlo, vhi):
                vref = int(np.clip((b0 + b1 + 1) // 2, max(b0, 1), b1))
                if plan == 'avg':
                    ck = NL.avg_key(hdr, p, z['sample'], rk, vref, NL.ratio_of(p, rk))
                elif plan == 'dyn':
                    ck = NL.dyn_key(p, z['sample'], rk, vref, NL.ratio_of(p, rk))
                else:
                    ck = NL.copy_key(p, z['sample'], sem, NL.ratio_of(p, rk))
                # a copy stored 2^-e (its peak within 0.9) plays with that much less attenuation
                fbands.append((b0, b1, ([], [], -ck[-1] * 20 * np.log10(2) * 10 / 0.4, ck)))
            # the copy moves its filter with the transposition: the level it gains or loses across
            # the key range comes back on a bipolar key-number modulator on the attenuation
            if khi > klo and not drum:
                off_ = NL.env_semis(p, rk, 100, NL.TS)
                off_ = float(np.median(off_)) if len(off_) else 0.0
                lslope = NL.level_slope(p, z['sample'], klo, khi, rk, lambda k: NL.base_semis(p, k) + off_)
                if abs(lslope) > 0.02:
                    # A (2k/127 - 1) cB with A = slope 635; the generator keeps the level at `key`, the
                    # correction shrunk where the generator would leave 0..1440
                    att_u = min(att_cb + (vp[2] * 10 / 0.4) + fb_[2][2] for vp in vpieces for fb_ in fbands)
                    amt_ = int(np.clip(round(lslope * 635), -32000, 32000))
                    adj = round(amt_ * (2 * key / 127 - 1) / 0.4)
                    if not 0 <= att_u - adj <= 1440:
                        amt_ = int(amt_ * (max(att_u, 0) if att_u - adj < 0 else 1440 - att_u) / max(abs(adj), 1)) if adj else 0
                        adj = round(amt_ * (2 * key / 127 - 1) / 0.4)
                    if amt_:
                        mods.append(struct.pack('<HHhHH', 0x0203, G['initialAttenuation'], amt_, 0, 0))
                        att_cb -= adj
        # LFO1 (tone) -> modulation LFO; LFO2 (partial) -> vibrato LFO (pitch only). Where LFO1 has no
        # filter or volume depth on this partial and LFO2 has, LFO2 takes the modulation LFO and LFO1's
        # pitch the vibrato LFO: an LFO2 of wave (+6, bit 5 ignored) 0 (triangle) or 3 (sine) starts at
        # note-on from 0 upwards for a positive depth like the player's LFO; its filter (+0x36) and amp
        # (+0x58) depths are in LFO1's units (0.389 cent; 3.06e-5 of the level); rate +8-9 / 655 Hz
        # (xp_probe, Saw Wave partial 1 alone: 4096 -> 1592 cents and 12.4 %, rate 1245 -> 2.26 Hz,
        # the same at every note). Other waves (square, saw, random) the player cannot follow.
        fade = int.from_bytes(hdr[8:10], 'big')
        f1 = int.from_bytes(p[0x34:0x36], 'big', signed=True) if fade and ftype in (0, 5, 6) else 0   # a baked filter holds its LFO in the copy
        a1 = int.from_bytes(p[0x56:0x58], 'big', signed=True) if fade else 0
        r2 = int.from_bytes(p[8:10], 'big')
        p2 = int.from_bytes(p[0x16:0x18], 'big', signed=True)
        f2 = int.from_bytes(p[0x36:0x38], 'big', signed=True) if ftype in (0, 5, 6) else 0
        a2 = int.from_bytes(p[0x58:0x5a], 'big', signed=True)
        w2 = p[6] & 0x1f
        lfo_vol = lambda a_: int(np.clip(round(np.sign(a_) * 20 * np.log10(1 + 0.0306 * abs(a_) / 1000) * 10), -960, 960))
        if r2 and w2 in (0, 3) and (f2 or a2) and not (f1 or a1):
            gens.append((G['freqModLFO'], int(round(hz_cents(r2 / 655)))))
            if p2:
                gens.append((G['modLfoToPitch'], int(round(p2 * 0.1))))
            if f2:
                gens.append((G['modLfoToFilterFc'], int(np.clip(round(f2 * 0.389), -12000, 12000))))
            if a2:
                gens.append((G['modLfoToVolume'], lfo_vol(a2)))
            if fade and p[0x15] & 0x7f:
                gens += [(G['freqVibLFO'], int(round(hz_cents(LFO1_RATE[hdr[5]])))),
                         (G['delayVibLFO'], tc(LFO1_DELAY[hdr[7]] + 0.5 * 1365.3 / fade)),
                         (G['vibLfoToPitch'], int(round(lfo1_pitch_cents(p[0x15]))))]
        else:
            if fade:
                rate = LFO1_RATE[hdr[5]]
                delay = LFO1_DELAY[hdr[7]] + 0.5 * 1365.3 / fade
                gens += [(G['freqModLFO'], int(round(hz_cents(rate)))), (G['delayModLFO'], tc(delay))]
                if p[0x15] & 0x7f:
                    gens.append((G['modLfoToPitch'], int(round(lfo1_pitch_cents(p[0x15])))))
                if f1:
                    gens.append((G['modLfoToFilterFc'], int(np.clip(round(f1 * 0.389), -12000, 12000))))
                if a1:
                    gens.append((G['modLfoToVolume'], int(np.clip(round(-20 * np.log10(1 + 0.0306 * abs(a1) / 1000) * 10), -960, 960))))
            if r2 and p2 and w2 in (0, 1, 2, 3, 4):
                gens += [(G['freqVibLFO'], int(round(hz_cents(r2 / 655)))), (G['vibLfoToPitch'], int(round(abs(p2) * 0.1)))]
        if not drum:
            gens = cc_modulators(hdr, p, gens, mods, fade, bool(r2 and w2 in (0, 3) and (f2 or a2) and not (f1 or a1)))
        # pitch envelope: only where the filter envelope leaves the modulation envelope free; else
        # (or with no transient worth an envelope) the pitch the note settles at stays in the tuning
        # (its sustain level: L4 other than 64 holds the note off its pitch, e.g. Car-Stop +111 c)
        pe, pe_rel, pe_rl = pitch_env(p, key, vel)
        busy = any(g == G['modEnvToFilterFc'] and v for _, _, (fg, _, _, _) in fbands for g, v in fg) or any(
            struct.unpack('<HHhHH', x)[1] == G['modEnvToFilterFc'] for _, _, (_, fm, _, _) in fbands for x in fm)
        pitch_base = 0
        if (np.ptp(pe) > 0.1 or abs(pe_rl) > 0.1) and not busy:
            me = fit_pitch_env(pe, pe_rel, pe_rl, np.sqrt(np.maximum(env / max(env.max(), 1e-9), 0)))
            if me:
                att_, hold_, dec_, sus_, rel_, amt, base = me
                gens += [(G['attackModEnv'], tc(att_)), (G['holdModEnv'], tc(hold_)), (G['decayModEnv'], tc(dec_)),
                         (G['sustainModEnv'], int(round((1 - sus_) * 1000))), (G['releaseModEnv'], tc(rel_)),
                         (G['modEnvToPitch'], int(np.clip(round(amt), -12000, 12000)))]
                pitch_base = int(round(base))
            else:
                pitch_base = int(round(100 * pe[-1]))
        elif np.ptp(pe) > 0.1 or abs(pe_rl) > 0.1 or abs(pe[-1]) > 0.005:
            pitch_base = int(round(100 * pe[-1]))
        if drum and not drum.get('noteoff', True):
            # the module ignores note-off on this key: the envelope just carries on. The release (a
            # straight line in dB from where the note stands) takes the slope that best follows the
            # model's own fall after a note-off at 0.1, 0.3, 0.6 or 1 s, down to -60 dB (the early
            # fall of a tom and the slow tail of a timpani alike)
            gd = dict(gens)
            ydb = 20 * np.log10(np.maximum(env / max(env.max(), 1e-9), 1e-6))
            num = den = 0.0
            for t_off in (0.1, 0.3, 0.6, 1.0):
                m = (T_GRID >= t_off) & (ydb > -60)
                if m.sum() > 2:
                    dt = T_GRID[m] - t_off
                    y0 = float(np.interp(t_off, T_GRID, ydb))
                    num += float(((y0 - ydb[m]) * dt).sum())
                    den += float((dt * dt).sum())
            fall = num / den if den > 0 else 0.0
            decays_out = gd.get(G['sustainVolEnv'], 0) >= 590 or ydb[-1] <= -60
            rel = tc(96 / max(fall, 96 / 20)) if decays_out and fall > 0 else (gd.get(G['decayVolEnv'], tc(1.0)) if decays_out else tc(20))
            gens = [(g, rel if g == G['releaseVolEnv'] else (gd.get(G['decayModEnv'], v) if g == G['releaseModEnv'] else v)) for g, v in gens]
        if drum:
            gens.append((G['scaleTuning'], 0))
            if drum['excl']:
                gens.append((57, drum['excl']))
        if start_delay:
            # the voice starts late (xp_probe: byte 4 -> 24.7 ms, 7 -> 41.7 ms after note-on, the TIME
            # table): its envelopes and LFOs wait (the sample itself starts at note-on in a SoundFont)
            gd = dict(gens)
            gens = [(g, v) for g, v in gens if g not in (G['delayModLFO'], G['delayVibLFO'])]
            gens.append((G['delayVolEnv'], tc(start_delay)))
            if G['modEnvToPitch'] in gd or any(G['modEnvToFilterFc'] in dict(fg) for _, _, (fg, _, _, _) in fbands):
                gens.append((G['delayModEnv'], tc(start_delay)))
            for g in (G['delayModLFO'], G['delayVibLFO']):
                if g in gd:
                    gens.append((g, tc(2 ** (gd[g] / 1200) + start_delay)))
                elif (G['freqModLFO'] if g == G['delayModLFO'] else G['freqVibLFO']) in gd:
                    gens.append((g, tc(start_delay)))
        # a two-stage decay (T3 to a level, then a slow T4): two zones on the same sample whose
        # amplitudes add (same start, pitch and filter, so in phase), each with its own volume
        # envelope; what the velocity and key time modulators moved the fitted times by carries over
        layers = [(gens, 0.0)]
        if split2:
            layers = []
            for lg, latt in split2:
                lgens = []
                for gg, v in gens:
                    if gg in VOL_TIMES and gg in lg:
                        v = int(np.clip(lg[gg] + (v - fitted[gg]), -12000, 8000))
                    elif gg in lg:
                        v = lg[gg]
                    lgens.append((gg, v))
                layers.append((lgens, latt))
        common[id(r)] = (layers, mods, att_cb, fbands, pitch_base)
        return common[id(r)]

    for r, klo, khi, flat, pkey in pieces:
        z = r[0]
        layers, mods, att_cb, fbands, pitch_base = range_part(r)
        for gens, latt in layers:
            P = M.pitch_register(p, pkey, hdr, in_loop=sample_retuned(z['sample']))
            cents = 1200 * (P - 0x38000) / 16384            # playback ratio at `pkey`
            tune = cents - 100 * kf * (pkey - z['root'])     # what the root plays at, cents
            if flat or drum:
                tune = cents                                   # every key of the range (the drum key) plays this pitch
            coarse_st = int(np.floor(tune / 100 + 0.5))
            fine = int(round(tune - 100 * coarse_st)) + pitch_base
            g = [(G['keyRange'], klo | khi << 8)] + gens + [(G['coarseTune'], coarse_st), (G['fineTune'], fine)]
            if drum:
                root = drum['key']
            else:
                if flat:
                    g.append((G['scaleTuning'], 0))
                elif abs(kf - 1) > 1e-6:
                    g.append((G['scaleTuning'], int(round(100 * kf))))
                root = z['root']
            g.append((G['overridingRootKey'], root))
            # one zone per velocity zone of the level's curve (attenuation at velocity 127, the amount of
            # the default concave velocity modulator, a linear velocity modulator where it helps) and of
            # the filter (its generators and modulators, the sample it plays)
            for v0, v1, ((vatt, vamount, vlin), (fg, fm, fatt, smp)) in _velocity_cut(
                    [[(a_, b_, pl) for a_, b_, *pl in vpieces], fbands]):
                sid, looped = samples.get(smp)
                att = int(np.clip(np.clip(round(att_cb + vatt * 10 / 0.4 + fatt), 0, 1440) + round(latt), 0, 1440))   # a layer keeps its offset even where the base is clamped at 0
                zg = [(G['velRange'], v0 | v1 << 8), (G['initialAttenuation'], att)] + g + fg + [
                    (G['sampleModes'], 1 if looped else 0), (G['sampleID'], sid)]
                zm = mods + fm + ([struct.pack('<HHhHH', 0x0102, G['initialAttenuation'], vlin, 0, 0)] if vlin else [])
                if drum and not drum.get('noteoff', True) and G['decayModEnv'] in dict(zg):
                    # the module ignores note-off on this key: the filter envelope carries on like the level's
                    # (the release above only sets the volume envelope; the filter generators arrive here with
                    # the velocity bands). A short filter release closed the TVF at note-off: Crash Cymbal 1
                    # fell 24 dB at a 0.3 s note-off on the hardware's smooth decay (emulation: no cutoff
                    # change after note-off on keys 38, 46, 49)
                    dm = dict(zg)[G['decayModEnv']]
                    zg = [(gg, v) for gg, v in zg if gg != G['releaseModEnv']] + [(G['releaseModEnv'], dm)]
                out.append((_order([(gg, v) for gg, v in zg if DEFAULTS.get(gg) != v]), vamount, zm))
    return out


# ---- the TVF as a SoundFont filter trajectory --------------------------------------------------
# One zone's filter is initialFilterFc + modEnvToFilterFc x the modulation envelope (attack, hold,
# linear decay to a sustain, release), clamped by the player to 1500..13500 cents, with key and
# velocity modulators on the cutoff, the envelope amount and the envelope times. The TVF is fitted
# where it is heard: the error of a SoundFont cutoff against the XP filter is judged on the note's
# own spectrum (the ROM sample at the zone's pitch) as a level and 1/3-octave shape difference.
G24 = 40 * 2 ** (np.arange(205) / 24)                  # 1/24-octave analysis grid, 40 Hz - 15.5 kHz
_B3 = np.round(3 * np.log2(G24 / 63)).astype(int)
_B3M = np.zeros((len(G24), 24))
_B3M[np.nonzero((_B3 >= 0) & (_B3 < 24))[0], _B3[(_B3 >= 0) & (_B3 < 24)]] = 1.0
FC_GRID = np.arange(1500, 13501, 25, dtype=float)
_SBINS, _FLH, _XPH = {}, {}, {}


def tvf_velocity(p, vel):
    """The velocity the TVF envelope's time sensitivity (0x4b, 0x4c) sees: the key velocity through
    the partial's velocity curve 0x2e (emulator: Barafon, Fat & Perky, EG+Rhodes 1 at 40-127)."""
    return FE.tvf_velocity(int(vel), p)          # 第 2 版: 曲線 0x126a6e[+2e & 15][v] (0x928a)


def tvf_depth_factor(p, vel):
    # 第 2 版: 0xb1b4 (表 0x55d2、TVF 用ベロシティ)。符号つきの倍率 (1.0 = そのまま)
    fac, flag = FE.tvf_depth_factor(p, FE.tvf_velocity(int(vel), p))
    return (-1.0 if flag else 1.0) * fac / 0x7fff


@itrace.trace_memo
def sample_bins(n):
    """Power of ROM sample n per G24 bin at its own pitch: its loop (tiled), or the first 0.5 s of a
    one-shot."""
    if n not in _SBINS:
        x, loop, _ = rom_signal(n)
        x = np.asarray(x, float)
        seg = x[loop[0]:loop[1]] if loop and loop[1] - loop[0] >= 16 else x[:16000]
        if loop and len(seg) < 8192:
            seg = np.tile(seg, 8192 // len(seg) + 1)[:8192]
        if len(seg) < 1024:
            seg = np.pad(seg, (0, 1024 - len(seg)))
        P = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
        f = np.fft.rfftfreq(len(seg), 1 / SR)
        idx = np.round(24 * np.log2(np.maximum(f, 1e-3) / 40)).astype(int)
        ok = (idx >= 0) & (idx < len(G24))
        _SBINS[n] = np.bincount(idx[ok], P[ok], minlength=len(G24))
    return _SBINS[n]


def note_bins(n, ratio):
    """sample_bins moved to the pitch it plays at (ratio)."""
    b = sample_bins(n)
    sh = 24 * np.log2(max(ratio, 1e-6))
    j = np.arange(len(G24)) - sh
    out = np.interp(j, np.arange(len(G24)), b, left=0.0, right=0.0)
    return out / max(out.sum(), 1e-30)


@itrace.trace_memo
def _fluid_h(q):
    if q not in _FLH:
        _FLH[q] = np.array([10 ** ((fluid_db(8.176 * 2 ** (c / 1200), q, G24, 32000) + fluid_db(8.176 * 2 ** (c / 1200), q, G24, 44100)) / 20)
                            for c in FC_GRID]) * 10 ** ((q / 10 - 3.01) / 20)       # the player's 1/sqrt(Q) gain left out
    return _FLH[q]


@itrace.trace_memo
def _xp_h(reg, damp):
    k = (int(reg), damp) if FIT_MODE == 'canonical' else (int(reg), round(damp, 3))
    if k not in _XPH:
        _XPH[k] = 10 ** (svf_db(min(2.0 ** ((int(reg) - 0x38000) / 16384) * 0.5, 1.9), damp, G24) / 10)
    return _XPH[k]


def filter_error(pw, regs_u, dmp_of, q):
    """E[i, j]: the XP filter at register regs_u[i] against the player's low-pass at FC_GRID[j]
    (Q q cB) on a note of spectrum pw: (level difference dB)^2 + mean square of the mean-removed
    1/3-octave difference over the bands within 30 dB of the XP output's peak (the evaluation's
    shape measure, its band selection taken from the module's side)."""
    Hf = _fluid_h(q) * pw[None, :]
    Hx = np.array([_xp_h(r, dmp_of(r)) for r in regs_u]) * pw[None, :]
    Lf, Lx = 10 * np.log10(Hf.sum(1) + 1e-30), 10 * np.log10(Hx.sum(1) + 1e-30)
    Bf, Bx = 10 * np.log10(Hf @ _B3M + 1e-30), 10 * np.log10(Hx @ _B3M + 1e-30)
    m = (Bx > Bx.max(1, keepdims=True) - 30).astype(float)          # nr x 24
    cnt = np.maximum(m.sum(1), 1)[:, None]
    s1 = (m @ Bf.T - (m * Bx).sum(1)[:, None]) / cnt                 # mean difference
    s2 = (m @ (Bf * Bf).T - 2 * (m * Bx) @ Bf.T + (m * Bx * Bx).sum(1)[:, None]) / cnt
    dL = Lf[None, :] - Lx[:, None]
    return dL ** 2 + np.maximum(s2 - s1 * s1, 0), dL


def audible_error(E, dL, a_db):
    """The error table judged as heard: frames within 40 dB of the note's peak (TVA level a_db) as
    E; quieter frames only by how far a brighter cutoff lifts them above that floor (a darker one
    goes unheard, a brighter one can bring a dying note back up)."""
    quiet = (a_db <= -40)[:, None]
    return np.where(quiet, np.maximum(a_db[:, None] + dL + 40, 0) ** 2, E)


def mod_attack(x):
    """The player's modulation-envelope attack at fraction x (0..1) of the attack time: convex (SF2.01
    8.1.3 #26: linear in Hz when applied to cents; FluidSynth: its convex table at 127 x,
    interpolated). Measured: attack 12.7 s -> 0.54 of the way at 1 s, 0.87 at half the time."""
    x = np.asarray(x, float)
    c = 1 + (5 / 12) * np.log10(np.maximum(x, 1e-9))
    return np.clip(np.where(x >= 1 / 127, c, x * 127 * (1 + (5 / 12) * np.log10(1 / 127))), 0.0, 1.0)


_FSHAPES = None


@itrace.trace_memo
def _filter_shapes():
    """As _mod_shapes, with the player's convex attack: for every (attack, hold, decay) the part that
    reaches the sustain and the part that decays away, on T_GRID[FIT_IDX]."""
    global _FSHAPES
    if _FSHAPES is None:
        params, _, _ = _mod_shapes()
        att = np.array([a for a, _, _ in params])[:, None]
        hold = np.array([h for _, h, _ in params])[:, None]
        dec = np.array([d_ for _, _, d_ in params])[:, None]
        t = T_GRID[FIT_IDX][None, :]
        rise = mod_attack(t / att)
        ramp = np.where(t < att, rise, np.where(t < att + hold, 1.0, np.maximum(1 - (t - att - hold) / dec, 0.0)))
        _FSHAPES = (params, rise, ramp)
    return _FSHAPES


_PROD = None


@itrace.trace_memo
def _mod_products():
    global _PROD
    if _PROD is None:
        _, U, Rr = _filter_shapes()
        _PROD = (U * U, Rr * Rr, U * Rr)
    return _PROD


def _env_ls(y, w, b_to=None, bounds=(1500, 13500)):
    """For every modulation-envelope shape: the weighted least-squares y ~ b + c0 U + c1 R with c0,
    c1 of one sign (sustain 0..1); where the frames leave b undetermined it takes b_to (the cutoff
    the TVF releases to, where the player's release ends). Returns (x (shapes x 3: b, c0, c1),
    weighted error)."""
    params, U, Rr = _filter_shapes()
    UU, RR, UR = _mod_products()
    sw, sy = w.sum(), (w * y).sum()
    su, sr = U @ w, Rr @ w
    suu, srr, sur = UU @ w, RR @ w, UR @ w
    suy, sry = U @ (w * y), Rr @ (w * y)
    n = len(su)
    Mm = np.empty((n, 3, 3))
    Mm[:, 0, 0], Mm[:, 0, 1], Mm[:, 0, 2] = sw, su, sr
    Mm[:, 1, 0], Mm[:, 1, 1], Mm[:, 1, 2] = su, suu, sur
    Mm[:, 2, 0], Mm[:, 2, 1], Mm[:, 2, 2] = sr, sur, srr
    rhs = np.stack([np.full(n, sy), suy, sry], -1)
    # a light ridge on the envelope terms: where the attack is too short for the base and the
    # sustained part to be told apart, the base takes the level (a huge base and amount cancelling
    # each other would fit the frames and nothing else)
    ridge = np.zeros((n, 3, 3))
    ridge[:, 2, 2] = 1e-6 * srr + 1e-12
    if b_to is None:
        ridge[:, 0, 0] = 1e-9 * sw
        ridge[:, 1, 1] = 1e-4 * suu + 1e-12
    else:
        # where the frames cannot tell the base from the sustained part (a short attack), the base
        # goes to where the TVF releases to: the player's release ends there (a light ridge only)
        ridge[:, 0, 0] = 1e-4 * sw
        ridge[:, 1, 1] = 1e-9 * suu + 1e-12
        rhs = rhs.copy()
        rhs[:, 0] += 1e-4 * sw * b_to
    x = np.linalg.solve(Mm + ridge, rhs[..., None])[..., 0]
    syy = (w * y * y).sum()
    err = syy - 2 * (x * rhs).sum(1) + np.einsum('ni,nij,nj->n', x, Mm, x)
    bad = x[:, 1] * x[:, 2] < 0
    if bad.any():
        err = np.where(bad, np.inf, err)
        for keep in ([0, 2], [0, 1]):            # c0 = 0 (sustain 0) or c1 = 0 (no decay)
            M2 = Mm[:, keep][:, :, keep] + ridge[:, :2, :2]
            r2 = rhs[:, keep]
            x2 = np.linalg.solve(M2, r2[..., None])[..., 0]
            e2 = syy - 2 * (x2 * r2).sum(1) + np.einsum('ni,nij,nj->n', x2, M2, x2)
            use = bad & (e2 < err)
            xf = np.zeros_like(x)
            xf[:, 0], xf[:, keep[1]] = x2[:, 0], x2[:, 1]
            x = np.where(use[:, None], xf, x)
            err = np.where(use, e2, err)
    # the base is initialFilterFc: where it would leave 1500..13500, held at the bound and the envelope
    # terms refitted (a base above 13500 the player would clamp only while the envelope is at 0)
    out_ = (x[:, 0] < bounds[0]) | (x[:, 0] > bounds[1])
    if out_.any():
        bb = np.clip(x[:, 0], *bounds)
        r2 = rhs[:, 1:] - bb[:, None] * Mm[:, 1:, 0]
        M2 = Mm[:, 1:, 1:] + ridge[:, 1:, 1:]
        c = np.linalg.solve(M2, r2[..., None])[..., 0]
        for j in (0, 1):                          # one sign: else the better single term
            k = 1 - j
            cs = np.zeros_like(c)
            cs[:, j] = r2[:, j] / np.maximum(M2[:, j, j], 1e-30)
            e_full = -2 * (c * r2).sum(1) + np.einsum('ni,nij,nj->n', c, M2, c)
            e_s = -2 * (cs * r2).sum(1) + np.einsum('ni,nij,nj->n', cs, M2, cs)
            bad2 = c[:, 0] * c[:, 1] < 0
            if j == 0:
                best_c, best_e = np.where(bad2[:, None], cs, c), np.where(bad2, e_s, e_full)
            else:
                use = bad2 & (e_s < best_e)
                best_c, best_e = np.where(use[:, None], cs, best_c), np.where(use, e_s, best_e)
        xb = np.stack([bb, best_c[:, 0], best_c[:, 1]], 1)
        eb = syy - 2 * bb * rhs[:, 0] + bb * bb * Mm[:, 0, 0] + best_e
        x = np.where(out_[:, None], xb, x)
        err = np.where(out_, eb, err)
    return x, err


def _g(tab, C):
    """Excess error (over the best cutoff) of cutoff curves C (..., frames) on a note's table."""
    xg = (np.minimum(np.maximum(C, 1500.0), 13499.9) - 1500) / 25
    i = xg.astype(np.int32)
    f = xg - i
    ar = np.arange(C.shape[-1])
    E = tab['E']
    return E[ar, i] * (1 - f) + E[ar, i + 1] * f - tab['Emin']


def _reweight(tab, S):
    """IRLS weights for a fitted curve S: the secant of the error in (cutoff error)^2 between S and
    halfway back to the best cutoff; the curvature at the best cutoff where S is close."""
    I = tab['I']
    d0 = S - I
    sec = (_g(tab, I + d0) - _g(tab, I + d0 / 2)) / np.maximum(0.75 * d0 * d0, 1.0)
    return tab['u'] * (np.where(np.abs(d0) > 50, np.maximum(sec, 0), tab['kap']) + 1e-9)


def filter_table(regs, dmp_of, pw, q, amp):
    """The per-frame error table of one note (FIT_IDX frames): E (frames x FC_GRID), the best cutoff
    I and its error (audible_error: frames more than 40 dB below the TVA peak count only where the
    cutoff would lift them back above that), the frame weights u (1 / (1 + t / 3 s), the first 0.5 s
    doubled: it sets the level the rest is heard against; normalised) and the curvature at I."""
    t = T_GRID[FIT_IDX]
    rq = regs[FIT_IDX].astype(np.int64) >> 8
    uniq, inv = np.unique(rq, return_inverse=True)
    E, dL = filter_error(pw, (uniq << 8) + 128, dmp_of, q)
    E, dL = E[inv], dL[inv]
    ar = np.arange(len(t))
    j0 = E.argmin(1)
    a_db = 20 * np.log10(np.maximum(amp[FIT_IDX] / max(amp.max(), 1e-12), 1e-9))
    E = audible_error(E, dL, a_db)
    u = FIT_DT / (1 + t / 3) * (1 + (t < 0.5))
    tab = {'t': t, 'E': E, 'I': FC_GRID[j0], 'Emin': E[ar, j0], 'u': u / max(u.sum(), 1e-12), 'dL': dL,
           'loud': (amp[FIT_IDX] / max(amp.max(), 1e-12)) ** 2 * FIT_DT * (a_db > -40)}
    I = tab['I']
    tab['kap'] = np.maximum((_g(tab, I + 300) + _g(tab, I - 300)) / (2 * 300.0 ** 2), 0)
    return tab


def _level_left(tab, C):
    """Loudness-weighted level (dB) of the player's low-pass along cutoff curve C (frames) against the
    XP's filter on one note's table (filter_error's dL; frames within 40 dB of the TVA peak)."""
    xg = (np.clip(C, 1500.0, 13499.9) - 1500) / 25
    i = xg.astype(np.int32)
    f = xg - i
    ar = np.arange(len(C))
    dl = tab['dL'][ar, i] * (1 - f) + tab['dL'][ar, i + 1] * f
    w = tab['loud']
    if w.sum() <= 0:
        return 0.0
    return float(10 * np.log10((w * 10 ** (dl / 10)).sum() / w.sum()))


@itrace.job_memo
def ref_candidates(tab, m=10):
    """The m envelope shapes (with b, c0, c1) whose trajectories best follow one note, by its true
    error: IRLS over every shape, each iteration judging all of them."""
    _, U, Rr = _filter_shapes()
    w = tab['u'] * (tab['kap'] + 1e-9)
    cands = {}
    for _ in range(5):
        x, err = _env_ls(tab['I'], w, tab.get('Irel'))
        pre = np.argsort(err)[:150]                   # the true error only for the best by the proxy
        C = x[pre, :1] + x[pre, 1:2] * U[pre] + x[pre, 2:3] * Rr[pre]
        obj = _g(tab, C) @ tab['u']
        order = np.argsort(obj)[:m]
        for j in order:
            s_ = int(pre[j])
            if s_ not in cands or obj[j] < cands[s_][0]:
                cands[s_] = (float(obj[j]), x[s_].copy())
        w = _reweight(tab, C[order[0]])
    return sorted(((o, s_, x) for s_, (o, x) in cands.items()), key=lambda r: r[0])[:m]


def _bases(t, att, hold, dec):
    rise = mod_attack(t / att)
    ramp = np.where(t < att, rise, np.where(t < att + hold, 1.0, np.maximum(1 - (t - att - hold) / dec, 0.0)))
    return rise, ramp


def _stack(tabs):
    """The samples' tables stacked (same frames): E (samples x frames x cutoffs) and the rest."""
    return {k: np.stack([t_[k] for t_ in tabs]) for k in ('E', 'Emin', 'u', 'kap', 'I')} | {'t': tabs[0]['t']}


def _g_all(st, C):
    xg = (np.minimum(np.maximum(C, 1500.0), 13499.9) - 1500) / 25
    i = xg.astype(np.int32)
    f = xg - i
    ns, nf = C.shape
    E = st['E']
    a0 = np.arange(ns)[:, None]
    a1 = np.arange(nf)[None, :]
    return E[a0, a1, i] * (1 - f) + E[a0, a1, i + 1] * f - st['Emin']


def joint_fit(st, dk, sv, fa, fh, fd, att, hold, dec, sus, use_v, prior, sref):
    """Base and envelope amount, each a constant plus a velocity term (source values sv), fitted over
    all samples (keys, velocities) at once with the shape's times as the zone scales them there
    (fa, fh, fd per sample): IRLS on the samples' true errors. The velocity terms are fitted as
    departures from the reference velocity (source value sref) and pulled towards `prior` (gb, mb,
    gA, mA: the reference note's fit scaled by the depth factor), so they only move where the notes
    ask for it; the parameters are kept to what the SoundFont can hold and judged as held, the prior
    itself among the candidates. st: _stack of the samples' tables, dk: key offset (cents) per
    sample. Returns (objective, gb, mb, gA, mA, per-sample objectives)."""
    t = st['t']
    ns = len(dk)
    Q = np.empty((ns, len(t)))
    for j in range(ns):
        U, Rr = _bases(t, att * fa[j], hold * fh[j], dec * fd[j])
        Q[j] = sus * U + (1 - sus) * Rr
    ds_ = (sv - sref)[:, None]
    X = np.stack([np.ones_like(Q), np.broadcast_to(ds_, Q.shape), Q, ds_ * Q], -1)   # ns, nf, 4
    cols = [0, 1, 2, 3] if use_v else [0, 2]
    Xc = X[..., cols].reshape(-1, len(cols))
    y = (st['I'] - dk[:, None]).ravel()
    w = (st['u'] * (st['kap'] + 1e-9)).ravel()
    gb0, mb0, gA0, mA0 = prior
    pr_c = np.array([gb0 + mb0 * sref, mb0, gA0 + mA0 * sref, mA0])     # the prior in centred terms
    pr = pr_c[cols]

    def judge(full_c):
        f = full_c.copy()
        g_ = np.array([f[0] - f[1] * sref, f[1], f[2] - f[3] * sref, f[3]])      # back to SoundFont terms
        g_[0] = np.clip(g_[0], 1500, 13500)
        g_[1:] = np.clip(g_[1:], -12000, 12000)
        fc_ = np.array([g_[0] + g_[1] * sref, g_[1], g_[2] + g_[3] * sref, g_[3]])
        S = X @ fc_ + dk[:, None]
        g = _g_all(st, S)
        per = (g * st['u']).sum(1)
        return float(per.sum()), g_, per, S
    o, g_, per, S = judge(pr_c)
    best = (o, *(float(v_) for v_ in g_), per)
    for _ in range(5):
        A = Xc.T @ (Xc * w[:, None])
        rhs_ = Xc.T @ (w * y)
        dg = np.diag(A).copy()
        lam = np.array([1e-4 if c in (0, 2) else 1e-2 for c in cols]) * max(dg.mean(), 1e-12)
        p_ = np.linalg.solve(A + np.diag(lam), rhs_ + lam * pr)
        full = pr_c.copy()
        full[cols] = p_
        if not use_v:
            full[1] = full[3] = 0.0
        o, g_, per, S = judge(full)
        if o < best[0]:
            best = (o, *(float(v_) for v_ in g_), per)
        I = st['I']
        d0 = S - I
        sec = (_g_all(st, I + d0) - _g_all(st, I + d0 / 2)) / np.maximum(0.75 * d0 * d0, 1.0)
        w = (st['u'] * (np.where(np.abs(d0) > 50, np.maximum(sec, 0), st['kap']) + 1e-9)).ravel()
    return best


_VS_TAB = {}


@itrace.trace_memo
def _shape_values(src, asrc):
    """A velocity modulator's source x amount-source value for velocities 0..127."""
    k = (src, asrc)
    if k not in _VS_TAB:
        _VS_TAB[k] = np.array([fs_vel(src, v) * (fs_vel(asrc, v) if asrc else 1.0) for v in range(128)])
    return _VS_TAB[k]


def vel_shape(target, vs):
    """(constant, [(source, amount source, weight)]) with constant + weight x source(v) x amount
    source(v) ~ target(v) over velocities vs, the best of VEL_SHAPES (least squares)."""
    target = np.asarray(target, float)
    vs = np.asarray(vs, int)
    if len(vs) < 2 or np.ptp(target) < 1e-6:
        return float(target.mean()) if len(target) else 0.0, []
    best = None
    for src, asrc in VEL_SHAPES:
        sv = _shape_values(src, asrc)[vs]
        B = np.stack([np.ones_like(sv), sv], 1)
        c = np.linalg.lstsq(B, target, rcond=None)[0]
        e = float(np.abs(B @ c - target).max())
        if best is None or e < best[0] - 1e-6:
            best = (e, src, asrc, c)
    _, src, asrc, (g0, m) = best
    return float(g0), [(src, asrc, float(m))]


def fs_vel(src, v):
    """The player's value (0..1) of a unipolar positive velocity source: linear v/128, concave and
    convex from its tables (FluidSynth fluid_conv.c)."""
    typ = src >> 10
    if typ == 0:
        return v / 128
    if typ == 1:
        return 1.0 if v >= 127 else float(np.clip(-(5 / 12) * np.log10((127 - v) / 127), 0, 1))
    return 0.0 if v <= 0 else 1 - float(np.clip(-(5 / 12) * np.log10(v / 127), 0, 1))


# velocity shapes one modulator makes: (source, amount source), the player multiplies the two
VEL_SHAPES = ((0x0002, 0), (0x0402, 0), (0x0802, 0), (0x0002, 0x0002), (0x0002, 0x0402), (0x0002, 0x0802))


def tvf_time_factor(p, i, vel, key):
    """log2 of the firmware's time factor for TVF segment i (0..4) at (key, velocity)."""
    kf = p[0x48] - 0x40 if i < 4 else p[0x49] - 0x40
    n = p[0x4b] - 0x40 if i < 2 else p[0x4c] - 0x40
    kt = M.time_factor_key(kf, key, p[0x46] if i < 4 else p[0x47], i == 4, 'tvf')
    return float(np.log2(kt * M.time_factor_vel(n, tvf_velocity(p, vel))))


def fit_filter_release(p, key, vel, held, rel_dur, rel_lv, creg, lim, dmp_of, q, pw, b, A, att, hold, dec, sus, running=False):
    """Release time (s, the player's: 100 % of the envelope per release time) whose trajectory after
    note-off best follows the TVF's (its held value to L5 over T5, straight in semitones), judged as
    the attack-to-sustain fit on the note's spectrum (audible_error), for note-offs at 0.5, 1 and 2 s,
    over the TVA's release; of the equally good, the one taking T5 from the value at a 1 s note-off."""
    segs = M.tva_envelope(p, key, vel)
    apk = max(float(M.envelope_curve(segs, T_GRID[:400], np.inf).max()), 1e-9)
    t = np.r_[np.arange(0.0, 0.2, 0.005), np.arange(0.2, 6.0, 0.02)]      # fine where short releases act
    dt = np.diff(np.r_[t, 6.0])
    cands = 2.0 ** (np.arange(-12000, 8001, 100) / 1200)
    trs, ws, sfs = [], [], []
    for t_off in (0.5, 1.0, 2.0):
        h0 = float(np.interp(t_off, T_GRID, held))
        x = np.minimum(t / max(rel_dur, 1e-4), 1.0)
        trs.append(xp_cutoff(creg + (h0 + (rel_lv - h0) * x) * M.UNITS, lim))
        a = M.envelope_curve(segs, t_off + t, t_off, running)
        ws.append(20 * np.log10(np.maximum(a / apk, 1e-9)))
        e_off = float(mod_attack(t_off / att)) if t_off < att else 1.0 if t_off < att + hold else max(1 - (1 - sus) * (t_off - att - hold) / dec, sus)
        sfs.append(e_off)
    regs = np.concatenate(trs)
    rq = regs.astype(np.int64) >> 8
    uq, iv = np.unique(rq, return_inverse=True)
    E0, dL0 = filter_error(pw, (uq << 8) + 128, dmp_of, q)
    Ej = [audible_error(E0[iv[j * len(t):(j + 1) * len(t)]], dL0[iv[j * len(t):(j + 1) * len(t)]], a_db) for j, a_db in enumerate(ws)]
    Eb = [e.min(1) for e in Ej]
    ar = np.arange(len(t))
    objs = []
    for rel in cands:
        tot = 0.0
        for j, e_off in enumerate(sfs):
            S = b + A * np.maximum(e_off - t / rel, 0.0)
            xg = (np.minimum(np.maximum(S, 1500.0), 13499.9) - 1500) / 25
            i = xg.astype(np.int32)
            f = xg - i
            g = Ej[j][ar, i] * (1 - f) + Ej[j][ar, i + 1] * f - Eb[j]
            tot += float((g * dt).sum())
        objs.append(tot)
    # among the equally good (a release not heard), the one that takes T5 from the value at a 1 s
    # note-off, as the TVF does
    e1 = sfs[1]
    rule = max(rel_dur, 0.001) / max(e1, 0.05)
    objs = np.array(objs)
    pen = objs + (objs.min() * 0.01 + 1e-4) * np.abs(np.log2(cands / rule))
    return float(cands[int(np.argmin(pen))])


def _time_mods(p, key, vel, att, hold, fall, vs, TF):
    """Velocity -> envelope time modulators for a shape fitted at (key, vel): each SoundFont stage
    takes the firmware's time factor of the segments it spans there (T1-T2: 0x4b, T3-T5: 0x4c,
    through the curved velocity), as a constant (timecents, added to the generator) plus one
    modulator shape. TF[i][j]: log2 factor of segment i at velocity vs[j]. Returns {generator:
    (constant, [(source, amount source, amount)])}."""
    out = {}
    if (p[0x4b] == 0x40 and p[0x4c] == 0x40) or len(vs) < 2:
        return out
    segs = tvf_segments(p, key, vel)
    edges = np.cumsum([0.0] + [d_ for d_, _ in segs[:4]])
    jv = int(np.clip(vel - vs[0], 0, len(vs) - 1))

    def stage_f(a0, a1):
        ov = np.array([max(0.0, min(a1, edges[k + 1]) - max(a0, edges[k])) for k in range(4)])
        if ov.sum() <= 0:
            k = int(np.clip(np.searchsorted(edges, a0, side='right') - 1, 0, 3))
            return TF[k]
        return ov @ TF[:4] / ov.sum()
    for gen, a0, a1 in ((G['attackModEnv'], 0.0, att), (G['holdModEnv'], att, att + hold), (G['decayModEnv'], att + hold, att + hold + fall),
                        (G['releaseModEnv'], None, None)):
        f = TF[4] if a0 is None else stage_f(a0, a1)
        tgt = 1200 * (f - f[jv])
        if np.ptp(tgt) >= 5:
            out[gen] = vel_shape(tgt, vs)
    return out


def _src_value(terms, v):
    return sum(m * _shape_values(src, asrc)[v] for src, asrc, m in terms)


def tvf_zone(p, key, klo, khi, vel, sample, vlo, vhi, hdr=None):
    """Filter generators and modulators of one zone (reference note: `key`, `vel`), and how well the
    fit follows each (key, velocity) it was judged on (info['per']). hdr: the tone header (tuning
    mode, running release)."""
    gens, mods, info = [], [], {}
    ftype = p[0x31]
    res = p[0x30] if ftype != 6 else 128
    lim = cutoff_limit(min(res, 127))
    dmp_of = (lambda r: 2.0) if ftype == 6 else (lambda r: damping(res, r))
    creg = M.cutoff_register(p, key)
    held, rel_dur, rel_lv, lv, vf = tvf_env(p, key, vel)
    regs = xp_cutoff(creg + held * M.UNITS, lim)
    c0reg = float(xp_cutoff(creg, lim))                 # the register the XP holds (as regs below)
    fc0, q0 = sf2_filter(c0reg, dmp_of(c0reg))
    uniq = {}
    cents = np.array([uniq.setdefault(int(r) >> 6, sf2_filter(r, dmp_of(r))[0]) for r in regs], float)
    fc_gen, q = float(fc0), int(q0)
    # keyfollow inside the zone (TVF bias), cents per key
    slope = 0.0
    if khi > klo:
        ks = np.arange(klo, khi + 1)
        bs = np.array([M.bias('fbias', p[0x32], p[0x33], k) for k in ks]) * 100
        sl = float(np.polyfit(ks, bs, 1)[0])
        if abs(sl) > 0.5 and np.abs(bs - (bs.mean() + sl * (ks - ks.mean()))).max() < 50 and fc0 < 13000:
            slope = sl
    if np.abs(cents - fc0).max() >= 5:
        pitch = lambda k: 2.0 ** ((M.pitch_register(p, k, hdr) - 0x38000) / 16384)
        amp = tva_curve(p, key, vel)
        t = T_GRID[FIT_IDX]
        a = amp[FIT_IDX] / max(amp.max(), 1e-12)
        loud = 20 * np.log10(np.maximum(a, 1e-9)) > -40
        # the Q where the note is loud, not at the static cutoff
        q = int(np.median([sf2_filter(r, dmp_of(r))[1] for r in regs[FIT_IDX][loud]])) if loud.any() else int(q0)
        v0, v1 = max(vlo, 1), max(vhi, vlo, 1)
        vs = np.arange(v0, v1 + 1)
        keys = sorted({key} | ({klo, khi} if khi > klo else set()))
        vels = sorted({vel} | {int(np.clip(v, v0, v1)) for v in (10, 40, 70, 100, 127)})
        tabs = {}
        for k in keys:
            ck = M.cutoff_register(p, k)
            for v in vels:
                he, _, lv5, _, _ = tvf_env(p, k, v)
                rk = xp_cutoff(ck + he * M.UNITS, lim)
                pwk = note_bins(sample, pitch(k))
                tabs[(k, v)] = tb = filter_table(rk, dmp_of, pwk, q, tva_curve(p, k, v) if (k, v) != (key, vel) else amp)
                # the cutoff the TVF releases to (L5): where the frames leave the base free it goes there;
                # where the TVF closes far below the note every dark enough cutoff sounds the same, and
                # the brightest of them is taken
                r5 = float(xp_cutoff(ck + lv5 * M.UNITS, lim))
                Er = filter_error(pwk, np.array([r5]), dmp_of, q)[0][0]
                tb['Irel'] = float(FC_GRID[int(np.nonzero(Er <= Er.min() + 1.0)[0][-1])])
        ref = tabs[(key, vel)]
        # velocity: the firmware scales the envelope's offsets by the depth factor (0x4a, curve 0x2e)
        f0 = tvf_depth_factor(p, vel)
        velsrc = None
        if f0 and p[0x4a] != 0x40 and len(vs) > 1:
            _, terms = vel_shape([tvf_depth_factor(p, v) / f0 for v in vs], vs)
            if terms:
                velsrc = terms[0][:2]
        sv = (lambda v: _shape_values(*velsrc)[v]) if velsrc else (lambda v: 0.0)
        # time keyfollow (+0x46-49, the TVF's own key curves) at the judged keys, re the zone's key
        kk_ = sorted({k for k, _ in tabs} | {key})
        g14 = dict(zip(kk_, time_kf_log2(p, kk_, 'tvf')[0]))
        params = _filter_shapes()[0]
        TF = np.array([[tvf_time_factor(p, i, v, key) for v in vs] for i in range(5)])
        kv = list(tabs)
        st = _stack([tabs[x_] for x_ in kv])
        dk = np.array([slope * (k - key) for k, _ in kv])
        svs = np.array([sv(v) for _, v in kv])
        fk = np.array([2.0 ** (g14[k] - g14[key]) for k, _ in kv])
        best = None
        for _, s_, x in ref_candidates(ref, 8):
            att, hold, dec = params[s_]
            b, c0, c1 = (float(v_) for v_ in x)
            A = c0 + c1
            sus = float(np.clip(c0 / A, 0, 1)) if abs(A) > 1e-9 else 0.0
            tm = _time_mods(p, key, vel, att, hold, dec, vs, TF)
            ff = {g_: np.array([2.0 ** ((c_ + _src_value(tt, v)) / 1200) for _, v in kv]) for g_, (c_, tt) in tm.items()}
            one = np.ones(len(kv))
            if velsrc:
                g0, terms = vel_shape([tvf_depth_factor(p, v) / f0 for v in vs], vs)
                m_ = terms[0][2] if terms else 0.0
                prior = (fc0 + (b - fc0) * g0, (b - fc0) * m_, A * g0, A * m_)
            else:
                prior = (b, 0.0, A, 0.0)
            r_ = joint_fit(st, dk, svs, fk * ff.get(G['attackModEnv'], one), fk * ff.get(G['holdModEnv'], one),
                           fk * ff.get(G['decayModEnv'], one), att, hold, dec, sus, velsrc is not None and v1 - v0 >= 16, prior, sv(vel))
            if best is None or r_[0] < best[0]:
                best = r_ + (att, hold, dec, sus, tm)
        obj, gb, mb, gA, mA, per, att, hold, dec, sus, tm = best
        info['per'] = {kv[j]: float(per[j]) for j in range(len(per))} if len(per) == len(kv) else {}
        # the level the fitted low-pass leaves against the XP's filter on the reference note (the fit
        # trades level for shape; a resonant SVF lifts the note where the player's biquad, normalised
        # by 1/sqrt(Q), does not): loudness-weighted over the held frames, back on the attenuation
        rise, ramp = _bases(ref['t'], att, hold, dec)
        Aref = gA + mA * sv(vel)
        info['level_db'] = _level_left(ref, gb + mb * sv(vel) + Aref * (sus * rise + (1 - sus) * ramp))
        # release: the time the player's release (100 % per release time from where the envelope stands)
        # best follows the TVF's T5 (to L5) on this note, for note-offs at 0.5, 1 and 2 s
        rel = fit_filter_release(p, key, vel, held, rel_dur, rel_lv, creg, lim, dmp_of, q,
                                 note_bins(sample, pitch(key)), gb + mb * sv(vel), gA + mA * sv(vel), att, hold, dec, sus,
                                 hdr is not None and M.release_runs(hdr))
        dec_sf2 = dec / max(1 - sus, 1e-3)
        fc_gen = gb
        if round(gA) == 0 and (not velsrc or round(mA) == 0):
            # no envelope left worth its generators (the modulation envelope stays free for the pitch);
            # a constant TVF offset stays in the base, with its velocity term
            info['env'] = False
            if velsrc and round(mb):
                mods.append(struct.pack('<HHhHH', velsrc[0], G['initialFilterFc'], int(np.clip(round(mb), -12000, 12000)), velsrc[1], 0))
            gens.append((G['initialFilterQ'], int(q)))
            info['gain_db'] = float(-10 * np.log10(10 ** ((q / 10 - 3.01) / 20))) + info['level_db']
            return _key_mod(gens, mods, info, slope, fc_gen, key)
        info['env'] = True
        gens += [(G['attackModEnv'], tc(att)), (G['holdModEnv'], tc(hold)), (G['decayModEnv'], tc(dec_sf2)),
                 (G['sustainModEnv'], int(round((1 - sus) * 1000))), (G['releaseModEnv'], tc(rel)),
                 (G['modEnvToFilterFc'], int(np.clip(round(gA), -12000, 12000)))]
        if velsrc:
            if round(mA):
                mods.append(struct.pack('<HHhHH', velsrc[0], G['modEnvToFilterFc'], int(np.clip(round(mA), -12000, 12000)), velsrc[1], 0))
            if round(mb):
                mods.append(struct.pack('<HHhHH', velsrc[0], G['initialFilterFc'], int(np.clip(round(mb), -12000, 12000)), velsrc[1], 0))
        for gen, (c_, tt) in tm.items():
            for src, asrc, m in tt:
                mods.append(struct.pack('<HHhHH', src, gen, int(np.clip(round(m), -12000, 12000)), asrc, 0))
            gens = [(gg, int(np.clip(v + round(c_), -12000, 8000)) if gg == gen else v) for gg, v in gens]
        # key -> envelope times inside the zone (T1-T4: 0x46/0x48, T5: 0x47/0x49: the firmware's key curve,
        # straight within the zone: partial_zones splits where it is not), timecents per key
        if khi > klo:
            ks = np.arange(klo, khi + 1)
            f14, f5 = time_kf_log2(p, ks, 'tvf')
            s14, s5 = (float(np.polyfit(ks, 1200 * f, 1)[0]) for f in (f14, f5))
            if abs(s14) * (khi - klo) >= 5:
                kn = -s14                                          # the player's sense: (60 - key) x amount
                gens += [(G['keynumToModEnvHold'], int(round(kn))), (G['keynumToModEnvDecay'], int(round(kn)))]
                gens = [(gg, int(np.clip(v - round(kn) * (60 - key), -12000, 8000)) if gg in (G['holdModEnv'], G['decayModEnv']) else v) for gg, v in gens]
                mods.append(struct.pack('<HHhHH', 0x0003, G['attackModEnv'], int(np.clip(round(-kn * 128), -32000, 32000)), 0, 0))
                gens = [(gg, int(np.clip(v + round(kn * key), -12000, 8000)) if gg == G['attackModEnv'] else v) for gg, v in gens]
            if abs(s5) * (khi - klo) >= 5:
                kn5 = -s5
                mods.append(struct.pack('<HHhHH', 0x0003, G['releaseModEnv'], int(np.clip(round(-kn5 * 128), -32000, 32000)), 0, 0))
                gens = [(gg, int(np.clip(v + round(kn5 * key), -12000, 8000)) if gg == G['releaseModEnv'] else v) for gg, v in gens]
    gens.append((G['initialFilterQ'], int(q)))
    # the player scales the filtered signal by 1/sqrt(Q) (FluidSynth: Q from the generator less 3.01 dB,
    # gain 1/sqrt(q_lin)): where Q is not the static cutoff's, the zone's attenuation keeps its level
    ql = lambda q_: 10 ** ((q_ / 10 - 3.01) / 20)
    if 'level_db' not in info:
        # a static TVF: the player's low-pass at its cutoff against the XP's on the note's spectrum
        pw0 = note_bins(sample, 2.0 ** ((M.pitch_register(p, key, hdr) - 0x38000) / 16384))
        _, dL0 = filter_error(pw0, np.array([c0reg]), dmp_of, q)
        info['level_db'] = float(np.interp(fc_gen, FC_GRID, dL0[0]))
    info['gain_db'] = float(-10 * np.log10(ql(q))) + info['level_db']
    return _key_mod(gens, mods, info, slope, fc_gen, key)


def _key_mod(gens, mods, info, slope, fc_gen, key):
    """The zone's key modulator on the cutoff (TVF bias, cents per key): the source whose reference
    key (0, 128 or 64: unipolar, negative, bipolar) keeps initialFilterFc inside 1500..13500."""
    if slope:
        srcs = ((0x0003, 0, slope * 128), (0x0103, 128, -slope * 128), (0x0203, 64, slope * 64))
        best = None
        for src, ref_k, amount in srcs:
            g_ = fc_gen - slope * (key - ref_k)
            margin = min(g_ - 1500, 13500 - g_)
            if abs(amount) < 32000 and (best is None or margin > best[0]):
                best = (margin, src, amount, g_)
        if best and best[0] >= 0:
            mods.append(struct.pack('<HHhHH', best[1], G['initialFilterFc'], int(round(best[2])), 0, 0))
            fc_gen = best[3]
    gens.append((G['initialFilterFc'], int(np.clip(round(fc_gen), 1500, 13500))))
    return gens, mods, info


@imemo.traced('tvf_bands', l1='job')
def tvf_bands(p, key, klo, khi, vel, sample, vlo, vhi, hdr=None):
    """The partial's filter as one zone over its velocity range, or, where one zone's velocity
    modulators cannot follow how the TVF changes with velocity (a sample velocity judged more than
    VSPLIT dB^2 worse on average than 1 dB^2 and 3 x the reference), as velocity bands fitted
    separately (split at the middle, at most three times). Returns [(vlo, vhi, gens, mods, gain dB)]:
    gain, the level change of the player's filter gain against the static cutoff's Q."""
    out = []
    todo = [(vlo, vhi, 0, None)]
    while todo:
        a, b_, depth, parent = todo.pop()
        fvel = int(np.clip(vel, max(a, 1), max(b_, 1)))
        g_, m_, info = tvf_zone(p, key, klo, khi, fvel, sample, a, b_, hdr)
        per = info.get('per', {})
        if parent is not None:
            # a band's own fit can land worse than the zone it was split from (its velocity terms
            # fitted over a narrow range; RubberBass 1 k76-81 v96-127: 140-270 against 1.5 at most):
            # judged on the notes both were fitted on, the better of the two holds the band
            pper = parent[2].get('per', {})
            common_ = [kv for kv in per if kv in pper]
            if common_ and np.mean([per[kv] for kv in common_]) > np.mean([pper[kv] for kv in common_]):
                g_, m_, info = parent
                per = {}
        split = False
        if per and depth < 2 and b_ - a >= 24:
            ref = per.get((key, fvel), min(per.values()))
            worst = max(per.values())
            split = worst > VSPLIT and worst > 3 * max(ref, 1e-3)
        if split:
            mid = (a + b_) // 2
            todo += [(a, mid, depth + 1, (g_, m_, info)), (mid + 1, b_, depth + 1, (g_, m_, info))]
        else:
            out.append((a, b_, g_, m_, info.get('gain_db', 0.0)))
    return sorted(out)


VSPLIT = 1.0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', required=True)
    ap.add_argument('--programs', default='0-127')
    ap.add_argument('--msb', type=int, default=0)
    ap.add_argument('--lsb', type=int, default=4)
    ap.add_argument('--gain-db', type=float, default=0.0, help='common level offset (dB)')
    ap.add_argument('--kits', help='drum kits from tools/sc8850_kits.py')
    ap.add_argument('--kit-programs', type=lambda x: {int(v) for v in x.split(',')}, default=None)
    ap.add_argument('--all', action='store_true', help='the whole map: several files named --out_NN.sf2 plus --out_drums.sf2')
    ap.add_argument('--only', action='append', help='with --all: tones (MMM-LLL-PPP, program from 1) and kits '
                    '(drum-000-LLL-PPP) as the evaluation names them (glob, repeatable)')
    ap.add_argument('--manifest', help='with --all: stable file manifest (tools/ibuild.py manifest); default: greedy packing')
    ap.add_argument('--fit-mode', default='canonical', help="sf2_filter: 'canonical' (v3) or 'legacy:<v2 snapshot.json>'")
    ap.add_argument('--jobs', type=int, default=None, help='with --all: worker processes (default: every CPU)')
    ap.add_argument('--diff', action='store_true', help='第 2 版: --lsb 1〜3 で 8850 マップと中身が違う音色だけ (差分ファイル)')
    ap.add_argument('--overflow', type=int, default=None, help='with --manifest: record limit that splits a file')
    a = ap.parse_args()
    global DIFF_FROM_8850
    DIFF_FROM_8850 = a.diff
    if a.all:
        set_fit_mode(a.fit_mode)
        if os.environ.get('INFRA_MEMO', 'off') != 'off':
            print('make_rom_sf2: INFRA_MEMO is used by tools/ibuild.py only; this run is a clean build', file=sys.stderr)
        man = json.load(open(a.manifest)) if a.manifest else None
        rep_ = {}
        build_all(a.out, a.lsb, a.gain_db, a.kits, jobs=a.jobs, only=a.only, manifest=man, overflow=a.overflow, report=rep_)
        if man is not None and rep_.get('changes'):
            with open(a.out + '_manifest.json', 'w') as f:
                json.dump(rep_['manifest'], f, indent=1)
            print(f'manifest changed ({"; ".join(rep_["changes"])}): {a.out}_manifest.json', file=sys.stderr)
        return
    progs = set()
    for part in a.programs.split(','):
        lo, hi = (int(x) for x in part.split('-')) if '-' in part else (int(part), int(part))
        progs |= set(range(lo, hi + 1))
    d = _ROM_D
    tones = [t for t in json.load(open(D.MAP)) if t['msb'] == a.msb and t['lsb'] == a.lsb and t['program'] in progs]
    tmp = tempfile.mkdtemp()
    samples = Samples(tmp)
    inst, tlist = {}, []
    for t in tones:
        hdr, parts = tone_bytes(d, t)
        zones = []
        for i, p in enumerate(parts):
            zones += partial_zones(hdr, p, samples, a.gain_db, plan=NL.plan(hdr, parts, i) if p[0x31] in NL.BAKED else None,
                                   keyoff=[q for q in parts if q[0] == 0xff])
        tid = f'{t["msb"]}-{t["lsb"]}-{t["program"]}'
        inst[tid] = zones
        tlist.append({'id': tid, 'name': t['name'], 'drum': False, 'msb': t['msb'], 'program': t['program']})
        print(f'{t["program"]:3d} {t["name"]:14s} {len(parts)} partials, {len(zones)} zones', file=sys.stderr)
    if a.kits:
        for kit in json.load(open(a.kits)):
            if a.kit_programs and kit['program'] not in a.kit_programs:
                continue
            zones = []
            for key, ref in enumerate(kit['refs']):
                if ref == 0xffff or ref >= 2640:
                    continue
                base = 0x100 + ref * 256
                khdr = d[base + 0x0c:base + 0x24]
                lvl = kit['level'][key]
                if lvl == 0:
                    continue
                pan = kit['pan'][key]
                drum = {'key': key, 'play': kit['pitch'][key], 'db': -40 * np.log10(lvl / 127),
                        'pan': 0 if pan == 0 else int(round((pan - 64) / 64 * 500)), 'excl': kit['group'][key],
                        'noteoff': bool(kit['flags'][key] & 1)}
                kps = [d[base + off:base + off + 0x6e] for off in (0x24, 0x92)]
                kps = [kp for kp in kps if kp[2:4] != b'\xff\xff']
                for i, kp in enumerate(kps):
                    zones += partial_zones(khdr, kp, samples, a.gain_db, drum, plan=NL.plan(khdr, kps, i, drum) if kp[0x31] in NL.BAKED else None)
            tid = f'kit-{kit["program"]}'
            inst[tid] = zones
            tlist.append({'id': tid, 'name': kit['name'], 'drum': True, 'msb': 0, 'program': kit['program']})
            print(f'kit {kit["program"]:3d} {kit["name"]:14s} {len(zones)} zones', file=sys.stderr)
    write_sf2(a.out, 'SC-8850 from ROM', tlist, inst, samples.store)
    print(f'{a.out}: {len(tlist)} presets, {len(samples.ids)} samples, {os.path.getsize(a.out) / 1e6:.1f} MB')




# ---- the XP state-variable filter against FluidSynth's biquad -----------------------------------
_FIT_F = np.geomspace(40, 14000, 120)
# sf2_filter is a pure function of its bucket (v3): the fit is made at the bucket's canonical point,
# register (key[0] << 6) + 32 and damping key[1], whoever asks first. Its results persist in the imemo
# table 'sf2_filter' (tools/imemo.py); the JSON fit cache (v2, last writer wins) is retired.
# --fit-mode legacy:<snapshot.json> reads a frozen v2 table (read-only, value-hashed in the traces;
# misses are fitted canonically and never written to it), only to reproduce v2 builds.
FIT_CACHE_VERSION = 3
FIT_CACHE_PATH = os.path.join(M.ROOT, 'local', 'rom_sf2', 'sf2_filter_cache.json')   # v2 only, never written
_FIT_CACHE = {}
_FIT_NEW = {}
_FIT_LEGACY = None
FIT_MODE = 'canonical'


def load_fit_snapshot(path):
    """A v2 fit cache JSON as the frozen table of the legacy mode."""
    d = json.load(open(path))
    if d.get('version') != 2:
        raise ValueError(f'{path}: not a v2 fit cache')
    out = {}
    for k, v in d['fits'].items():
        a, b = k.split(',')
        out[(int(a), float(b))] = tuple(v)
    return out


def set_fit_mode(mode):
    """'canonical' (v3) or 'legacy:<snapshot.json>'. Called before any job (worker initialisation)."""
    global _FIT_LEGACY, FIT_MODE
    _FIT_CACHE.clear()
    _XPH.clear()
    if mode in (None, '', 'canonical'):
        _FIT_LEGACY, FIT_MODE = None, 'canonical'
    elif mode.startswith('legacy:'):
        _FIT_LEGACY, FIT_MODE = load_fit_snapshot(mode[7:]), mode
    else:
        raise ValueError(mode)


def _take_new_fits():
    """The canonical fits this process made since the last call: a job hands them to the main process, whose
    later pools (the drum jobs) inherit them. In-process only (v3 fits are a pure function of their key)."""
    global _FIT_NEW
    out, _FIT_NEW = _FIT_NEW, {}
    return out


def _fit_key(reg, damp):
    return (int(reg) >> 6, round(damp, 2))


def svf_db(f, q, freqs, fs=SR):
    """Magnitude (dB) of the XP's Chamberlin low-pass (coefficient f, damping q) at 32 kHz."""
    z1 = np.exp(-2j * np.pi * freqs / fs)
    # (1 - z1) L - f z1 B = 0 ;  f L + (1 - z1 + f q z1) B = f X
    a11, a12 = 1 - z1, -f * z1
    a21, a22 = f, 1 - z1 + f * q * z1
    det = a11 * a22 - a12 * a21
    L = (-a12 * f) / det
    return 20 * np.log10(np.abs(L) + 1e-12)


def fluid_db(fc, qgen, freqs, fs):
    """FluidSynth's low-pass (RBJ biquad, Q from the generator minus 3.01 dB, gain 1/sqrt(Q))."""
    q_lin = 10 ** ((qgen / 10 - 3.01) / 20)
    w = 2 * np.pi * min(fc, fs * 0.45) / fs
    alpha = np.sin(w) / (2 * q_lin)
    b1 = 1 - np.cos(w)
    b0 = b2 = b1 / 2
    a0, a1, a2 = 1 + alpha, -2 * np.cos(w), 1 - alpha
    g = 1 / np.sqrt(q_lin)
    z = np.exp(-1j * 2 * np.pi * freqs / fs)
    h = g * (b0 + b1 * z + b2 * z * z) / (a0 + a1 * z + a2 * z * z)
    return 20 * np.log10(np.abs(h) + 1e-12)


_FLUID = None


@itrace.trace_memo
def _fluid_table():
    """FluidSynth low-pass responses for every (cutoff cents, Q cB) on the fit grid, at 32 and 44.1 kHz."""
    global _FLUID
    if _FLUID is None:
        fcs = np.arange(1500, 13501, 25)
        qs = np.arange(0, 400, 10)
        R = np.array([[fluid_db(8.176 * 2 ** (c / 1200), q, _FIT_F, 32000) + fluid_db(8.176 * 2 ** (c / 1200), q, _FIT_F, 44100)
                       for q in qs] for c in fcs]) / 2
        _FLUID = (fcs, qs, R.reshape(-1, len(_FIT_F)))
    return _FLUID


@imemo.traced('sf2_filter', key=_fit_key, l1='process')
def sf2_filter(reg, damp):
    """initialFilterFc (cents) and initialFilterQ (cB) whose FluidSynth response (averaged over
    32 and 44.1 kHz) is closest in shape to the XP filter with cutoff register `reg` and damping
    `damp`: the level apart (the zone's attenuation takes it, tvf_zone gain_db), so a strong resonance
    keeps its peak (Big Blue, damping 0.17: 5 cB with the player's 1/sqrt(Q) gain judged in, where
    the XP lifts the note 8.7 dB)."""
    key = (int(reg) >> 6, round(damp, 2))
    if _FIT_LEGACY is not None and key in _FIT_LEGACY:
        return _FIT_LEGACY[key]
    if key in _FIT_CACHE:
        return _FIT_CACHE[key]
    reg, damp = (key[0] << 6) + 32, key[1]              # the bucket's canonical point (v3)
    f = min(2.0 ** ((reg - 0x38000) / 16384) * 0.5, 1.9)
    target = svf_db(f, damp, _FIT_F)
    w = np.where(target > target.max() - 40, 1.0, 0.2)
    fcs, qs, R = _fluid_table()
    D_ = R - target[None, :]
    off = (D_ * w[None, :]).sum(axis=1, keepdims=True) / w.sum()
    e = ((D_ - off) ** 2 * w[None, :]).sum(axis=1)
    i = int(np.argmin(e))
    out = (int(fcs[i // len(qs)]), int(qs[i % len(qs)]))
    _FIT_CACHE[key] = out
    _FIT_NEW[key] = out
    return out




# ---- writer: one instrument per partial, shared generators in its global zone -------------------
def split_global(zones):
    """(global generators, [(zone generators, velocity amount, modulators)]) for one partial's zones:
    a generator with the same value in every zone moves to the instrument's global zone."""
    if not zones:
        return [], []
    keep_local = {43, 44, 53, 58}                       # ranges, sample and root stay per zone
    common = None
    for gens, _, _ in zones:
        cur = {(g, v) for g, v in gens if g not in keep_local}
        common = cur if common is None else common & cur
    # a zone-level value would override the global one, so a generator only goes global when
    # every zone has it with the same value
    counts = {}
    for gens, _, _ in zones:
        for g, _ in gens:
            counts[g] = counts.get(g, 0) + 1
    glob = sorted((g, v) for g, v in common if counts[g] == len(zones))
    gset = set(glob)
    return glob, [([(g, v) for g, v in gens if (g, v) not in gset], a, m) for gens, a, m in zones]


GEN_ORDER = {43: 0, 44: 1}                                # keyRange, velRange first; sampleID last


def _order(gens):
    return sorted(gens, key=lambda gv: (GEN_ORDER.get(gv[0], 2), gv[0] == 53))


def compose_info(bank_name):
    return lst(b'INFO', chunk(b'ifil', struct.pack('<HH', 2, 4)), chunk(b'isng', zstr('EMU8000')),
               chunk(b'INAM', zstr(bank_name)),
               chunk(b'ICMT', zstr('Built from the SC-8850 ROMs through a decoded model of its firmware. Personal use.')))


# Modulators every instrument's global zone carries. The first two switch off the SoundFont default velocity ->
# filter cutoff. The third replaces the default CC91 -> reverb send (20 % at 127): the SC-8850's reverb send is
# about 12 dB stronger at every CC91 value (wet/dry energy of three Piano 1 notes, emulation vs FluidSynth with
# its default reverb, CC91 40 / 64 / 127: -16.8 / -12.7 / -6.7 dB vs -28.8 / -24.7 / -18.8 dB), so 80 %
# (x4, +12 dB). CC93 -> chorus already matches (-7.7 vs -7.6 dB at 40) and keeps the default.
INST_GLOBAL_MODS = [struct.pack('<HHhHH', 0x0102, 8, 0, 0x0000, 0), struct.pack('<HHhHH', 0x0102, 8, 0, 0x0C02, 0),
                    struct.pack('<HHhHH', 0x00DB, 16, 800, 0, 0),
                    struct.pack('<HHhHH', 0x0081, 6, 0, 0, 0),    # CC1 -> vibrato LFO: per zone (cc_modulators)
                    struct.pack('<HHhHH', 0x000D, 6, 0, 0, 0)]    # channel pressure: no effect by default


def common_mods(zones):
    """Modulators every zone of an instrument carries (the same bytes): written once in its global zone,
    where they act on every zone exactly as they would per zone (none of them is overridden at zone level)."""
    if not zones:
        return []
    first = list(dict.fromkeys(zones[0][2]))
    return [m for m in first if all(m in z[2] for z in zones[1:])]


def compose_pdta(presets, sample_headers):
    """(pdta bytes, record counts {igen, ibag, imod, pgen, pbag}) of write_rom_sf2."""
    headers = sample_headers + [name20('EOS') + bytes(26)]
    vel2fc = INST_GLOBAL_MODS
    inst, ibag, igen, imod = [], [], [], []
    phdr, pbag, pgen = [], [], []
    for pr in presets:
        phdr.append(name20(pr['name']) + struct.pack('<HHHIII', pr['program'], pr['bank'], len(pbag), 0, 0, 0))
        for iname, glob, zones in pr['instruments']:
            if not zones:
                continue
            pbag.append(struct.pack('<HH', len(pgen), 0))
            pgen.append(struct.pack('<Hh', 41, len(inst)))
            inst.append(name20(iname) + struct.pack('<H', len(ibag)))
            ibag.append(struct.pack('<HH', len(igen), len(imod)))          # global zone
            shared = common_mods(zones)
            imod.extend(vel2fc + shared)
            igen.extend(struct.pack('<Hh', g, v) for g, v in _order(glob))
            for gens, amount, mods in zones:
                ibag.append(struct.pack('<HH', len(igen), len(imod)))
                imod.append(struct.pack('<HHhHH', 0x0502, 48, amount, 0, 0))
                imod.extend(m for m in mods if m not in shared)
                igen.extend(struct.pack('<Hh', g, v) for g, v in _order(gens))
    if max(len(igen), len(ibag), len(imod), len(pgen), len(pbag)) >= 1 << 16:
        raise OverflowError(f'{len(igen)} generators / {len(ibag)} zones / {len(imod)} modulators')
    inst.append(name20('EOI') + struct.pack('<H', len(ibag)))
    ibag.append(struct.pack('<HH', len(igen), len(imod)))
    igen.append(bytes(4))
    phdr.append(name20('EOP') + struct.pack('<HHHIII', 0, 0, len(pbag), 0, 0, 0))
    pbag.append(struct.pack('<HH', len(pgen), 0))
    pgen.append(bytes(4))
    counts = {'igen': len(igen), 'ibag': len(ibag), 'imod': len(imod) + 1, 'pgen': len(pgen), 'pbag': len(pbag)}
    pdta = lst(b'pdta', chunk(b'phdr', b''.join(phdr)), chunk(b'pbag', b''.join(pbag)), chunk(b'pmod', bytes(10)),
               chunk(b'pgen', b''.join(pgen)), chunk(b'inst', b''.join(inst)), chunk(b'ibag', b''.join(ibag)),
               chunk(b'imod', b''.join(imod) + bytes(10)), chunk(b'igen', b''.join(igen)), chunk(b'shdr', b''.join(headers)))
    return pdta, counts


class RawStore:
    """Sample data of one file from ready entries (sample_entry): the bytes and headers SampleStore makes."""

    def __init__(self):
        self.smpl, self.sm24, self.headers, self.pos, self.keys = [], [], [], 0, []

    def add_entry(self, key, e):
        name, a, b, n, ls, le, root, npts = e
        p = self.pos
        self.headers.append(name20(name) + struct.pack('<IIIIIBbHH', p, p + n, p + ls, p + le, SR, root, 0, 0, 1))
        self.smpl.append(a)
        self.sm24.append(b)
        self.pos += npts
        self.keys.append(key)
        return len(self.headers) - 1


class Composed:
    """One SoundFont file in memory: INFO, the sdta pieces and pdta, written as write_rom_sf2 wrote it."""

    def __init__(self, info, store, pdta, counts=None):
        self.info, self.pdta, self.counts = info, pdta, counts
        self.sample_keys = list(store.keys)
        smpl, sm24 = list(store.smpl), list(store.sm24)
        # an odd number of sample points gets one more (silent) point: sm24 then has an even size with no
        # pad byte, which every reader accepts (BASS rejects an odd-sized sm24 with BASS_ERROR_FILEFORM)
        if sum(len(x) for x in sm24) % 2:
            smpl.append(b'\0\0')
            sm24.append(b'\0')
        n_smpl, n_sm24 = sum(len(x) for x in smpl), sum(len(x) for x in sm24)
        pad24 = n_sm24 % 2
        self.sdta_size = 4 + 8 + n_smpl + 8 + n_sm24 + pad24
        self.sdta = ([b'LIST' + struct.pack('<I', self.sdta_size) + b'sdta', b'smpl' + struct.pack('<I', n_smpl)] + smpl +
                     [b'sm24' + struct.pack('<I', n_sm24)] + sm24 + ([b'\0'] if pad24 else []))
        self.head = b'RIFF' + struct.pack('<I', 4 + len(info) + 8 + self.sdta_size + len(pdta)) + b'sfbk'

    def pieces(self):
        return [self.head, self.info] + self.sdta + [self.pdta]

    def size(self):
        return len(self.head) + len(self.info) + 8 + self.sdta_size + len(self.pdta)

    def pdta_offset(self):
        return len(self.head) + len(self.info) + 8 + self.sdta_size

    def digests(self):
        """{info_sha, sdta_sha, pdta_sha, file_md5}: sha256 of each part, md5 of the whole file."""
        import hashlib
        hs, md = hashlib.sha256(), hashlib.md5()
        for x in self.sdta:
            hs.update(x)
        for x in self.pieces():
            md.update(x)
        return {'info_sha': hashlib.sha256(self.info).hexdigest(), 'sdta_sha': hs.hexdigest(),
                'pdta_sha': hashlib.sha256(self.pdta).hexdigest(), 'file_md5': md.hexdigest(), 'bytes': self.size()}

    def write(self, path):
        if os.path.lexists(path):                   # a new file: never write into a (hardlinked) old one
            os.remove(path)
        with open(path, 'wb') as f:
            for x in self.pieces():
                f.write(x)


def write_rom_sf2(path, bank_name, presets, store):
    """presets: [{'name', 'bank', 'program', 'instruments': [(name, global gens, zones)]}]."""
    import shutil
    from make_sf2 import chunk, lst, zstr, name20
    headers = store.headers + [name20('EOS') + bytes(26)]
    vel2fc = INST_GLOBAL_MODS
    inst, ibag, igen, imod = [], [], [], []
    phdr, pbag, pgen = [], [], []
    for pr in presets:
        phdr.append(name20(pr['name']) + struct.pack('<HHHIII', pr['program'], pr['bank'], len(pbag), 0, 0, 0))
        for iname, glob, zones in pr['instruments']:
            if not zones:
                continue
            pbag.append(struct.pack('<HH', len(pgen), 0))
            pgen.append(struct.pack('<Hh', 41, len(inst)))
            inst.append(name20(iname) + struct.pack('<H', len(ibag)))
            ibag.append(struct.pack('<HH', len(igen), len(imod)))          # global zone
            shared = common_mods(zones)
            imod.extend(vel2fc + shared)
            igen.extend(struct.pack('<Hh', g, v) for g, v in _order(glob))
            for gens, amount, mods in zones:
                ibag.append(struct.pack('<HH', len(igen), len(imod)))
                imod.append(struct.pack('<HHhHH', 0x0502, 48, amount, 0, 0))
                imod.extend(m for m in mods if m not in shared)
                igen.extend(struct.pack('<Hh', g, v) for g, v in _order(gens))
    if max(len(igen), len(ibag), len(imod), len(pgen), len(pbag)) >= 1 << 16:
        raise OverflowError(f'{len(igen)} generators / {len(ibag)} zones / {len(imod)} modulators')
    inst.append(name20('EOI') + struct.pack('<H', len(ibag)))
    ibag.append(struct.pack('<HH', len(igen), len(imod)))
    igen.append(bytes(4))
    phdr.append(name20('EOP') + struct.pack('<HHHIII', 0, 0, len(pbag), 0, 0, 0))
    pbag.append(struct.pack('<HH', len(pgen), 0))
    pgen.append(bytes(4))
    info = lst(b'INFO', chunk(b'ifil', struct.pack('<HH', 2, 4)), chunk(b'isng', zstr('EMU8000')),
               chunk(b'INAM', zstr(bank_name)),
               chunk(b'ICMT', zstr('Built from the SC-8850 ROMs through a decoded model of its firmware. Personal use.')))
    pdta = lst(b'pdta', chunk(b'phdr', b''.join(phdr)), chunk(b'pbag', b''.join(pbag)), chunk(b'pmod', bytes(10)),
               chunk(b'pgen', b''.join(pgen)), chunk(b'inst', b''.join(inst)), chunk(b'ibag', b''.join(ibag)),
               chunk(b'imod', b''.join(imod) + bytes(10)), chunk(b'igen', b''.join(igen)), chunk(b'shdr', b''.join(headers)))
    # an odd number of sample points gets one more (silent) point: sm24 then has an even size with no
    # pad byte, which every reader accepts (BASS rejects an odd-sized sm24 with BASS_ERROR_FILEFORM)
    if store.sm24.tell() % 2:
        store.smpl.write(b'\0\0')
        store.sm24.write(b'\0')
    n_smpl, n_sm24 = store.smpl.tell(), store.sm24.tell()
    pad24 = n_sm24 % 2
    sdta_size = 4 + 8 + n_smpl + 8 + n_sm24 + pad24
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
    return len(igen), len(ibag)


# ---- the whole map -----------------------------------------------------------------------------
class _SampleRefs:
    """Stands in for Samples in worker processes: zones name ROM sample numbers, remapped later."""

    def __init__(self):
        self.rom = M.rom()
        self.used = set()

    def get(self, n):
        self.used.add(n)
        if isinstance(n, tuple) and n[0] == 'take':
            return n, n[6]
        return n, W.loops(self.rom, n[1] if isinstance(n, tuple) else n)


def tone_id(t, lsb=4):
    """The tone's name as the evaluation and the manifests give it: MMM-LLL-PPP (program from 1)."""
    return f"{t['msb']:03d}-{lsb:03d}-{t['program'] + 1:03d}"


def kit_id(kit, lsb=4):
    return f"drum-000-{lsb:03d}-{kit['program'] + 1:03d}"


# ---- worker processes --------------------------------------------------------------------------
_CFG = {'fit_mode': 'canonical', 'memo': None, 'audit': False, 'tmp': None, 'allowed': (), 'conservative': None}


def worker_config(**kw):
    """The settings every worker process gets (fork inherits them anyway; spawn, the Mac's default, does not)."""
    cfg = dict(_CFG)
    cfg['fit_mode'] = FIT_MODE
    cfg.update(kw)
    return cfg


def worker_init(cfg):
    global _AUDIT
    _CFG.update(cfg)
    if cfg.get('pdeathsig') and sys.platform.startswith('linux'):
        import ctypes
        import signal
        ctypes.CDLL('libc.so.6', use_errno=True).prctl(1, signal.SIGKILL)     # PR_SET_PDEATHSIG: die with the build
    if cfg.get('tmp'):
        tempfile.tempdir = cfg['tmp']
        os.environ['TMPDIR'] = cfg['tmp']
    if cfg.get('fit_mode') != FIT_MODE:
        set_fit_mode(cfg.get('fit_mode'))
    _AUDIT = bool(cfg.get('audit'))
    memo = cfg.get('memo')
    itrace.init(TOOLS_DIR, enabled=bool(memo), allowed_dirs=cfg.get('allowed', ()), conservative=cfg.get('conservative'))
    if memo:
        # memo mode: fits come only from the traced sf2_filter memo (complete traces), never from a cache
        # inherited by fork from the coordinator, whose entries would skip svf_db/fluid_db in the trace
        _FIT_CACHE.clear()
        imemo.configure(True, memo['root'], role='worker', verify=memo.get('verify', 0.0), force=memo.get('force', ()),
                        seed=memo.get('seed'), producer_id=memo.get('producer_id'))
    else:
        imemo.configure(False)


def make_pool(jobs, cfg):
    from concurrent.futures import ProcessPoolExecutor
    import multiprocessing as mp
    ctx = mp.get_context('fork' if sys.platform.startswith('linux') else 'spawn')
    return ProcessPoolExecutor(jobs, mp_context=ctx, initializer=worker_init, initargs=(cfg,))


_AUDIT = False


def _job_samples(used):
    """The sample data of the baked copies a job made (tools/nonlp.py keys), converted while the bake is at
    hand (SPEC 2.2 f): the bake data stay with the job (itrace.trace_memo keep='job') and their scale
    exponents are in the keys, so the main process need not bake them again. With the memo on they go to
    the 'sample_data' memo; else they travel back with the job result."""
    out = {}
    for k in sorted((k for k in used if isinstance(k, tuple)), key=NL.sample_order):
        e = sample_entry(k)
        if not imemo.C.on:
            out[k] = e
    return out


def _run_job(fn, args, skip):
    import time as _t
    itrace.job_start()
    w0, c0 = _t.time(), _t.process_time()
    try:
        before = itrace.globals_digest() if _AUDIT else None
        try:
            r = fn(*args)
        except Exception as e:                      # one tone must not stop the bank
            if skip is None:
                raise
            print(skip(e), file=sys.stderr)
            r = skip(None)
        side = {'samples': _job_samples(r[2])}
        if before is not None:
            itrace.check_mutation(before, itrace.globals_digest())
        side['memo'] = imemo.take_payload() if imemo.C.on else None
        side['fits'] = _take_new_fits()
        side['wall'], side['cpu'] = round(_t.time() - w0, 3), round(_t.process_time() - c0, 3)
        return r + (side,)
    finally:
        itrace.job_end()


def _tone_job(args):
    tone, gain_db = args
    return _run_job(_tone_job_, (tone, gain_db),
                    lambda e: f'skipped {tone["msb"]}/{tone["program"]} {tone["name"]}: {e!r}' if e is not None else (tone, [], set()))


# Tones whose sound a SoundFont voice cannot build from the ROM: they play the firmware's own rendering, prepared
# from the fixed emulation's takes by tools/take_bake.py (the emulation matches the hardware for these tones,
# the ROM build did not: Bird 2 739 cents off in brightness, Jetplane 8 dB / 2126 cents, Horse-Gallop 11 dB ...;
# gmcmp/sfxcheck.py). The manifest is read here, at import, so its digests are part of the tools' fingerprint.
TAKE_BAKE_DIR = os.environ.get('TAKE_BAKE_DIR', '/mnt/work/infra/tmp/take_bake')
try:
    TAKE_BAKE = json.load(open(os.path.join(TAKE_BAKE_DIR, 'manifest.json')))['tones']
except (OSError, ValueError):
    TAKE_BAKE = {}
TAKE_LOOPS = {z['npy']: z['loop'] for t in TAKE_BAKE.values() for l in t['layers'] for z in l['zones'] if z['loop']}
TAKE_GAIN_DB = 0.0          # the takes' level against the ROM build's (the evaluation's lvl for these tones)
TAKE_VEL_AMOUNT = 0         # no velocity curve: each velocity layer plays at its take's own level (a compensating
                            # curve left the layers 43 dB apart in FluidSynth: Siren -20.5 dB at 24, +22.4 at 127)


def take_insts(tid, name, refs):
    """[(name, global gens, zones)] of a TAKE_BAKE tone: one instrument, a zone per take (key range x velocity
    layer); the take's velocity is baked in, so a layer plays at its take's level whatever the velocity inside it."""
    zones = []
    for layer in TAKE_BAKE[tid]['layers']:
        comp = 10 ** (TAKE_GAIN_DB / 20)
        for z in layer['zones']:
            key = ('take', tid, z['npy'], z['digest'], z['root'], float(comp), bool(z['loop']))
            sid, looped = refs.get(key)
            gens = [(G['keyRange'], z['key_lo'] | z['key_hi'] << 8), (G['velRange'], layer['lo'] | layer['hi'] << 8),
                    (G['releaseVolEnv'], tc(min(z['release'], 20)))]
            if looped:
                gens.append((G['sampleModes'], 1))
                if z['decay_rate'] > 0.5:
                    gens += [(G['holdVolEnv'], tc(z['loop_time'])), (G['decayVolEnv'], tc(96 / z['decay_rate'])),
                             (G['sustainVolEnv'], 960)]
            gens += [(G['overridingRootKey'], z['root']), (G['sampleID'], sid)]
            zones.append((gens, TAKE_VEL_AMOUNT, []))
    return [(f'{name[:14]} T', [], zones)]


@imemo.traced('_tone_job_', ser='json', l1=None)
def _tone_job_(tone, gain_db):
    d = _ROM_D
    refs = _SampleRefs()
    if tone_id(tone) in TAKE_BAKE:
        return tone, take_insts(tone_id(tone), tone['name'], refs), refs.used
    hdr, parts = tone_bytes(d, tone)
    plans = {i: NL.plan(hdr, parts, i) for i, p in enumerate(parts) if p[0x31] in NL.BAKED}
    insts = []
    for i, p in enumerate(parts):
        glob, zones = split_global(partial_zones(hdr, p, refs, gain_db, plan=plans.get(i), keyoff=[q for q in parts if q[0] == 0xff]))
        if zones:
            insts.append((f'{tone["name"][:14]} {i + 1}', glob, zones))
    return tone, insts, refs.used


def _drum_job(args):
    return _run_job(_drum_job_, tuple(args), None)


@imemo.traced('_drum_job', ser='json', l1=None)
def _drum_job_(ref, pitch, group, noteoff, gain_db):
    d = _ROM_D
    refs = _SampleRefs()
    base = 0x100 + ref * 256
    khdr = d[base + 0x0c:base + 0x24]
    zones = []
    drum = {'key': 60, 'play': pitch, 'db': 0.0, 'pan': 0, 'excl': group, 'noteoff': noteoff}
    kps = [d[base + off:base + off + 0x6e] for off in (0x24, 0x92)]
    kps = [kp for kp in kps if kp[2:4] != b'\xff\xff']
    for i, kp in enumerate(kps):
        zones += partial_zones(khdr, kp, refs, gain_db, drum, plan=NL.plan(khdr, kps, i, drum) if kp[0x31] in NL.BAKED else None)
    # key-agnostic: the whole key range, the preset zone picks the key
    zones = [([(43, 0 | 127 << 8) if g == 43 else (g, v) for g, v in gens], a, m) for gens, a, m in zones]
    glob, zones = split_global(zones)
    name = d[base:base + 12].decode('ascii', 'replace').rstrip()
    return (ref, pitch, group, noteoff), (name[:16], glob, zones), refs.used


def _remap(zones_or_glob, ids):
    return [(g, ids[v] if g == 53 else v) for g, v in zones_or_glob]


# ---- selection, files ------------------------------------------------------------------------------
def select_all(lsb, kits_path, only):
    """(tones in the old sort order, kits, drum job keys) of a build (--only: globs on tone and kit names)."""
    import fnmatch
    picked = lambda name: not only or any(fnmatch.fnmatch(name, pat) for pat in only)
    tones = sorted((t for t in ROM_MAP if t['lsb'] == lsb and picked(tone_id(t, lsb))),
                   key=lambda t: (t['msb'] != 0, t['program'], t['msb']))
    if DIFF_FROM_8850 and lsb != 4:
        # 第 2 版: 旧マップは 8850 マップの同じ (MSB, プログラム) と鳴らすパーシャルが違う音色だけ (差分ファイル)
        d = _ROM_D if _ROM_D is not None else open(M.DATA, 'rb').read()
        ref = {(t['msb'], t['program']): t for t in ROM_MAP if t['lsb'] == 4}
        def same(t):
            r = ref.get((t['msb'], t['program']))
            try:
                return r is not None and D.live_partials(d, t) == D.live_partials(d, r)
            except Exception:
                return False
        tones = [t for t in tones if not same(t)]
    kits = [k for k in json.load(open(kits_path)) if picked(kit_id(k, lsb))] if kits_path else []
    keys = sorted({(ref, kit['pitch'][k], kit['group'][k], bool(kit['flags'][k] & 1))
                   for kit in kits for k, ref in enumerate(kit['refs']) if ref < 2640 and kit['level'][k]})
    return tones, kits, keys


GREEDY_LIMIT = 62000
DIFF_FROM_8850 = False      # 第 2 版: --diff (旧マップは 8850 マップとの差分だけ)
OVERFLOW = 65000            # a file of a manifest splits where igen, ibag, imod, pgen or pbag would pass this


def tone_counts(insts):
    """(igen, ibag, imod, pgen, pbag) records one tone's instruments add to a file's pdta (compose_pdta)."""
    ig = ib = im = pg = pb = 0
    for _, glob, zones in insts:
        if not zones:
            continue
        pb += 1
        pg += 1
        ib += 1 + len(zones)
        shared = common_mods(zones)
        im += len(INST_GLOBAL_MODS) + len(shared) + sum(1 + sum(1 for x in m if x not in shared) for _, _, m in zones)
        ig += len(glob) + sum(len(z) for z, _, _ in zones)
    return ig, ib, im, pg, pb


def greedy_files(done, limit=GREEDY_LIMIT):
    """The old packing (unchanged): files filled in order up to `limit` generators (approximate count)."""
    files, cur, gens = [], [], 0
    for tone, insts, used in done:
        g = sum(len(gl) + sum(len(z[0]) + 1 for z in zs) + 2 for _, gl, zs in insts)
        if cur and gens + g > limit:
            files.append(cur)
            cur, gens = [], 0
        cur.append((tone, insts, used))
        gens += g
    if cur:
        files.append(cur)
    return [{'index': i + 1, 'inam': f'SC-8850 ROM {i + 1}', 'members': grp} for i, grp in enumerate(files)]


def assign_files(manifest, done, lsb=4, overflow=None):
    """File membership from a stable manifest (SPEC 2.6), the same for clean and incremental builds.
    done: [(tone, insts, used)] of the selected tones in the old sort order. Returns (files [{'index', 'inam',
    'members'}], the updated manifest, [changes]):
    1. a manifest tone goes to its file, in manifest order;
    2. a selected tone not in the manifest is appended to the last melodic file, in the old sort order;
    3. a manifest tone not selected is skipped (membership does not change);
    4. a file whose record counts (igen, ibag, imod, pgen, pbag with their terminal records) would pass
       `overflow` splits at the first manifest tone that crosses it; the tail moves to a new file appended
       at the end (repeated while a file still overflows)."""
    import copy
    man = copy.deepcopy(manifest)
    lim = overflow or man.get('overflow', OVERFLOW)
    by_id = {tone_id(r[0], lsb): r for r in done}
    listed = {tid for f in man['files'] for tid in f['tones']}
    changes = []
    extra = [tone_id(r[0], lsb) for r in done if tone_id(r[0], lsb) not in listed]
    if extra:
        man['files'][-1]['tones'] = man['files'][-1]['tones'] + extra
        changes.append(f"append {' '.join(extra)} to {man['files'][-1]['index']:02d}")
    i = 0
    while i < len(man['files']):
        f = man['files'][i]
        tot, cut, seen = [1] * 5, None, 0
        for j, tid in enumerate(f['tones']):
            r = by_id.get(tid)
            if r is None:
                continue
            tot = [a + b for a, b in zip(tot, tone_counts(r[1]))]
            if max(tot) > lim:
                cut = j
                break
            seen += 1
        if cut is not None:
            if not seen:
                raise OverflowError(f"tone {f['tones'][cut]} alone passes {lim} records")
            nxt = max(ff['index'] for ff in man['files']) + 1
            man['files'].append({'index': nxt, 'inam': f'SC-8850 ROM {nxt}', 'tones': f['tones'][cut:]})
            f['tones'] = f['tones'][:cut]
            changes.append(f"split {f['index']:02d} -> {f['index']:02d},{nxt:02d} at {man['files'][-1]['tones'][0]}")
        i += 1
    if changes:
        man.setdefault('history', []).append({'at': imemo.utcnow(), 'change': '; '.join(changes)})
    files = [{'index': f['index'], 'inam': f['inam'], 'members': [by_id[t] for t in f['tones'] if t in by_id]}
             for f in man['files']]
    return [f for f in files if f['members']], man, changes


def compose_file(entry, provider):
    """One melodic file from its tone results; provider(sample key) -> sample_entry."""
    group = entry['members']
    store = RawStore()
    ids = {}
    for n in sorted(set().union(*(u for _, _, u in group)), key=NL.sample_order):
        ids[n] = store.add_entry(n, provider(n))
    presets = [{'name': t['name'], 'bank': t['msb'], 'program': t['program'],
                'instruments': [(nm, _remap(gl, ids), [(_remap(z, ids), a, m) for z, a, m in zs]) for nm, gl, zs in insts]}
               for t, insts, _ in group]
    pdta, counts = compose_pdta(presets, store.headers)
    return Composed(compose_info(entry['inam']), store, pdta, counts)


def drum_presets(kits):
    """The kits' preset zones (key, level, pan per key), pointing at shared instruments by drum job key."""
    presets = []
    for kit in kits:
        zones = []
        for k, ref in enumerate(kit['refs']):
            if ref >= 2640 or not kit['level'][k]:
                continue
            key = (ref, kit['pitch'][k], kit['group'][k], bool(kit['flags'][k] & 1))
            pan = kit['pan'][k]
            zones.append((key, k, -40 * np.log10(kit['level'][k] / 127), 0 if pan == 0 else int(round((pan - 64) / 64 * 500))))
        presets.append({'name': kit['name'], 'bank': 128, 'program': kit['program'], 'zones': zones})
    return presets


def compose_drums(kits, dr, provider):
    store = RawStore()
    ids = {}
    for n in sorted(set().union(*(u for _, _, u in dr)), key=NL.sample_order):
        ids[n] = store.add_entry(n, provider(n))
    inst_of = {k: (nm, _remap(gl, ids), [(_remap(z, ids), a, m) for z, a, m in zs]) for k, (nm, gl, zs), _ in dr}
    pdta, counts = compose_drum_pdta(drum_presets(kits), inst_of, store.headers)
    comp = Composed(compose_info('SC-8850 ROM drums'), store, pdta, counts)
    comp.n_inst = len(inst_of)
    return comp


def run_jobs(fn, args, jobs, chunksize, cfg=None):
    with make_pool(jobs, cfg or worker_config()) as ex:
        return list(ex.map(fn, args, chunksize=chunksize))


def build_all(out_prefix, lsb, gain_db, kits_path, jobs=None, limit=62000, only=None, manifest=None, overflow=None,
              report=None, cfg=None):
    """The whole map (clean build): tone and drum jobs in worker processes, then the files, greedily packed
    as before or, with a manifest, as it assigns them (assign_files). report: filled with the results,
    the files' digests and the updated manifest (tools/ibuild.py)."""
    import time as _time
    if jobs is None:   # the CPUs this process may use (a container's share, not the host's count)
        jobs = len(os.sched_getaffinity(0)) if hasattr(os, 'sched_getaffinity') else os.cpu_count()
    t0 = _time.time()
    tones, kits, keys = select_all(lsb, kits_path, only)
    done = run_jobs(_tone_job, [(t, gain_db) for t in tones], jobs, 4, cfg)
    t1 = _time.time()
    baked = {}
    for r in done:
        baked.update(r[3]['samples'])
        _FIT_CACHE.update(r[3]['fits'])           # canonical fits: the drum pool (forked later) inherits them
    done = [r[:3] for r in done]

    def provider(n):
        e = baked.get(n)
        return e if e is not None else sample_entry(n)
    if manifest is not None:
        files, man, changes = assign_files(manifest, done, lsb, overflow)
    else:
        files, man, changes = greedy_files(done, limit), None, []
    written, frep = [], []
    for f in files:
        itrace.job_start()
        comp = compose_file(f, provider)
        path = f'{out_prefix}_{f["index"]:02d}.sf2'
        comp.write(path)
        written.append(path)
        group = f['members']
        lo = min((t['msb'], t['program']) for t, _, _ in group)
        hi = max((t['msb'], t['program']) for t, _, _ in group)
        print(f'{path}: {len(group)} presets (bank/program {lo} - {hi}), {len(comp.sample_keys)} samples, {comp.counts["igen"]} generators, '
              f'{os.path.getsize(path) / 1e6:.1f} MB', file=sys.stderr)
        if report is not None:
            frep.append({'name': os.path.basename(path), 'index': f['index'], 'inam': f['inam'],
                         'tones': [tone_id(t, lsb) for t, _, _ in group], 'sample_keys': comp.sample_keys,
                         'counts': comp.counts, **comp.digests()})
    itrace.job_start()
    t2 = _time.time()
    dr, drep = [], None
    if kits_path:
        dr = run_jobs(_drum_job, [k + (gain_db,) for k in keys], jobs, 8, cfg)
        for r in dr:
            baked.update(r[3]['samples'])
        dr = [r[:3] for r in dr]
        comp = compose_drums(kits, dr, provider)
        path = f'{out_prefix}_drums.sf2'
        comp.write(path)
        written.append(path)
        print(f'{path}: {len(kits)} kits, {comp.n_inst} shared instruments, {len(comp.sample_keys)} samples, {comp.counts["igen"]} generators, '
              f'{os.path.getsize(path) / 1e6:.1f} MB', file=sys.stderr)
        if report is not None:
            drep = {'name': os.path.basename(path), 'inam': 'SC-8850 ROM drums', 'kits': [kit_id(k, lsb) for k in kits],
                    'sample_keys': comp.sample_keys, 'counts': comp.counts, **comp.digests()}
    itrace.job_start()
    if report is not None:
        report.update({'done': done, 'dr': dr, 'kits': kits, 'files': frep, 'drums': drep, 'manifest': man, 'changes': changes,
                       'timing': {'tone_pool_s': round(t1 - t0, 2), 'files_s': round(t2 - t1, 2), 'drums_s': round(_time.time() - t2, 2),
                                  'total_s': round(_time.time() - t0, 2)}})
    return written


def compose_drum_pdta(presets, inst_of, sample_headers):
    """(pdta bytes, record counts) of write_drum_sf2."""
    headers = sample_headers + [name20('EOS') + bytes(26)]
    vel2fc = INST_GLOBAL_MODS
    inst, ibag, igen, imod, index = [], [], [], [], {}
    for key, (nm, glob, zones) in inst_of.items():
        if not zones:
            continue
        index[key] = len(inst)
        inst.append(name20(nm) + struct.pack('<H', len(ibag)))
        ibag.append(struct.pack('<HH', len(igen), len(imod)))
        shared = common_mods(zones)
        imod.extend(vel2fc + shared)
        igen.extend(struct.pack('<Hh', g, v) for g, v in _order(glob))
        for gens, amount, mods in zones:
            ibag.append(struct.pack('<HH', len(igen), len(imod)))
            imod.append(struct.pack('<HHhHH', 0x0502, 48, amount, 0, 0))
            imod.extend(m for m in mods if m not in shared)
            igen.extend(struct.pack('<Hh', g, v) for g, v in _order(gens))
    phdr, pbag, pgen = [], [], []
    for pr in presets:
        phdr.append(name20(pr['name']) + struct.pack('<HHHIII', pr['program'], pr['bank'], len(pbag), 0, 0, 0))
        for key, k, db, pan in pr['zones']:
            if key not in index:
                continue
            pbag.append(struct.pack('<HH', len(pgen), 0))
            pgen.append(struct.pack('<HH', 43, k | k << 8))
            if round(db * 10 / 0.4):
                pgen.append(struct.pack('<Hh', 48, int(np.clip(round(db * 10 / 0.4), 0, 1440))))
            if pan:
                pgen.append(struct.pack('<Hh', 17, pan))
            pgen.append(struct.pack('<Hh', 41, index[key]))
    if max(len(igen), len(ibag), len(imod), len(pgen), len(pbag)) >= 1 << 16:
        raise OverflowError(f'{len(igen)} generators / {len(pgen)} preset generators')
    inst.append(name20('EOI') + struct.pack('<H', len(ibag)))
    ibag.append(struct.pack('<HH', len(igen), len(imod)))
    igen.append(bytes(4))
    phdr.append(name20('EOP') + struct.pack('<HHHIII', 0, 0, len(pbag), 0, 0, 0))
    pbag.append(struct.pack('<HH', len(pgen), 0))
    pgen.append(bytes(4))
    counts = {'igen': len(igen), 'ibag': len(ibag), 'imod': len(imod) + 1, 'pgen': len(pgen), 'pbag': len(pbag)}
    pdta = lst(b'pdta', chunk(b'phdr', b''.join(phdr)), chunk(b'pbag', b''.join(pbag)), chunk(b'pmod', bytes(10)),
               chunk(b'pgen', b''.join(pgen)), chunk(b'inst', b''.join(inst)), chunk(b'ibag', b''.join(ibag)),
               chunk(b'imod', b''.join(imod) + bytes(10)), chunk(b'igen', b''.join(igen)), chunk(b'shdr', b''.join(headers)))
    return pdta, counts


def write_drum_sf2(path, bank_name, presets, inst_of, store):
    """Kits whose preset zones (key range, level, pan) point at instruments shared between kits."""
    import shutil
    from make_sf2 import chunk, lst, zstr, name20
    headers = store.headers + [name20('EOS') + bytes(26)]
    vel2fc = INST_GLOBAL_MODS
    inst, ibag, igen, imod, index = [], [], [], [], {}
    for key, (nm, glob, zones) in inst_of.items():
        if not zones:
            continue
        index[key] = len(inst)
        inst.append(name20(nm) + struct.pack('<H', len(ibag)))
        ibag.append(struct.pack('<HH', len(igen), len(imod)))
        shared = common_mods(zones)
        imod.extend(vel2fc + shared)
        igen.extend(struct.pack('<Hh', g, v) for g, v in _order(glob))
        for gens, amount, mods in zones:
            ibag.append(struct.pack('<HH', len(igen), len(imod)))
            imod.append(struct.pack('<HHhHH', 0x0502, 48, amount, 0, 0))
            imod.extend(m for m in mods if m not in shared)
            igen.extend(struct.pack('<Hh', g, v) for g, v in _order(gens))
    phdr, pbag, pgen = [], [], []
    for pr in presets:
        phdr.append(name20(pr['name']) + struct.pack('<HHHIII', pr['program'], pr['bank'], len(pbag), 0, 0, 0))
        for key, k, db, pan in pr['zones']:
            if key not in index:
                continue
            pbag.append(struct.pack('<HH', len(pgen), 0))
            pgen.append(struct.pack('<HH', 43, k | k << 8))
            if round(db * 10 / 0.4):
                pgen.append(struct.pack('<Hh', 48, int(np.clip(round(db * 10 / 0.4), 0, 1440))))
            if pan:
                pgen.append(struct.pack('<Hh', 17, pan))
            pgen.append(struct.pack('<Hh', 41, index[key]))
    if max(len(igen), len(ibag), len(imod), len(pgen), len(pbag)) >= 1 << 16:
        raise OverflowError(f'{len(igen)} generators / {len(pgen)} preset generators')
    inst.append(name20('EOI') + struct.pack('<H', len(ibag)))
    ibag.append(struct.pack('<HH', len(igen), len(imod)))
    igen.append(bytes(4))
    phdr.append(name20('EOP') + struct.pack('<HHHIII', 0, 0, len(pbag), 0, 0, 0))
    pbag.append(struct.pack('<HH', len(pgen), 0))
    pgen.append(bytes(4))
    info = lst(b'INFO', chunk(b'ifil', struct.pack('<HH', 2, 4)), chunk(b'isng', zstr('EMU8000')),
               chunk(b'INAM', zstr(bank_name)),
               chunk(b'ICMT', zstr('Built from the SC-8850 ROMs through a decoded model of its firmware. Personal use.')))
    pdta = lst(b'pdta', chunk(b'phdr', b''.join(phdr)), chunk(b'pbag', b''.join(pbag)), chunk(b'pmod', bytes(10)),
               chunk(b'pgen', b''.join(pgen)), chunk(b'inst', b''.join(inst)), chunk(b'ibag', b''.join(ibag)),
               chunk(b'imod', b''.join(imod) + bytes(10)), chunk(b'igen', b''.join(igen)), chunk(b'shdr', b''.join(headers)))
    # an odd number of sample points gets one more (silent) point: sm24 then has an even size with no
    # pad byte, which every reader accepts (BASS rejects an odd-sized sm24 with BASS_ERROR_FILEFORM)
    if store.sm24.tell() % 2:
        store.smpl.write(b'\0\0')
        store.sm24.write(b'\0')
    n_smpl, n_sm24 = store.smpl.tell(), store.sm24.tell()
    pad24 = n_sm24 % 2
    sdta_size = 4 + 8 + n_smpl + 8 + n_sm24 + pad24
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
    return len(igen)


if __name__ == '__main__':
    main()
