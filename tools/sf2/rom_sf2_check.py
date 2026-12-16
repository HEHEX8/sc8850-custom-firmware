#!/usr/bin/env python3
"""Compares a ROM-built SoundFont (tools/sf2/make_rom_sf2.py) with the firmware running on 88lib:
the same notes rendered by FluidSynth and by the emulated module (state normalised, effects off),
note by note: level (dB, one common offset removed), 1/3-octave spectrum shape at 0-0.25 s and
0.5-1 s, and the level curve while held and after release.

    local/venv/bin/python tools/sf2/rom_sf2_check.py local/SC-8850_ROM_test.sf2 --programs 0-7
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_tone_decode as D  # noqa: E402
from sf2_check import write_midi  # noqa: E402

SR = 32000
NOTES = [(36, 100), (48, 64), (60, 127), (60, 80), (72, 100), (84, 50)]
HOLD, GAP = 2.0, 1.5


def bands(x):
    x = x[:8192]
    if len(x) < 1024:
        return np.full(24, -200.0)
    p = (np.abs(np.fft.rfft(x * np.hanning(len(x))[:, None], 8192, axis=0)) ** 2).sum(axis=1)
    f = np.fft.rfftfreq(8192, 1 / SR)
    return np.array([10 * np.log10(p[(f >= 63 * 2 ** (b / 3 - 1 / 6)) & (f < 63 * 2 ** (b / 3 + 1 / 6))].sum() + 1e-30) for b in range(24)])


def curve(x, n=640):
    m = len(x) // n
    return 10 * np.log10((x[:m * n] ** 2).sum(axis=1).reshape(m, n).mean(axis=1) + 1e-30)


def onset(x):
    a = np.abs(x).max(axis=1)
    return int(np.argmax(a > a.max() * 1e-3)) if a.max() > 0 else 0


def emulate(tone, ch=0):
    s = X.Script()
    s.reset()
    s.program(ch, tone['msb'], tone['lsb'], tone['program'])
    s.lines.append('audio')
    out = []
    for key, vel in NOTES:
        s.mark(f'{key}-{vel}')
        s.midi(bytes([0x90 | ch, key, vel]))
        s.wait(HOLD)
        s.midi(bytes([0x80 | ch, key, 0]))
        s.wait(GAP)
        s.mark(f'{key}-{vel} end')
    segs, audio = X.run(s, audio=True)
    # audio starts with the reset; cut by marks (sample times are absolute, audio begins at boot end)
    return segs, audio


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('sf2')
    ap.add_argument('--programs', default='0-7')
    ap.add_argument('--msb', type=int, default=0)
    ap.add_argument('--lsb', type=int, default=4)
    ap.add_argument('--drum', action='store_true', help='programs are drum kits (channel 10)')
    a = ap.parse_args()
    global NOTES
    if a.drum:
        NOTES = [(36, 100), (38, 100), (40, 80), (42, 100), (46, 100), (49, 100), (51, 90), (56, 100), (60, 100), (64, 100), (70, 100), (76, 100)]
    progs = set()
    for part in a.programs.split(','):
        lo, hi = (int(x) for x in part.split('-')) if '-' in part else (int(part), int(part))
        progs |= set(range(lo, hi + 1))
    tones = [t for t in json.load(open(D.MAP)) if t['msb'] == a.msb and t['lsb'] == a.lsb and t['program'] in progs] if not a.drum else \
        [{'msb': 0, 'lsb': a.lsb, 'program': p, 'name': f'kit {p}'} for p in sorted(progs)]
    tmp = tempfile.mkdtemp()
    rows = []
    for t in tones:
        segs, audio = emulate(t, 9 if a.drum else 0)
        boot = 10 * SR
        mid, wav = os.path.join(tmp, 'c.mid'), os.path.join(tmp, 'c.wav')
        starts = write_midi(mid, NOTES, t['msb'], 0, t['program'], a.drum, HOLD, GAP)
        subprocess.run(['fluidsynth', '-ni', '-g', '1.0', '-r', str(SR), '-R', '0', '-C', '0', '-O', 'float', '-T', 'wav',
                        '-F', wav, a.sf2, mid], check=True, capture_output=True)
        _, ren = wavfile.read(wav)
        ren = ren.astype(np.float64)
        for (key, vel), t0 in zip(NOTES, starts):
            sg = segs[f'{key}-{vel}']
            e = audio[sg['on'] - boot:sg['end'] - boot].astype(np.float64)
            r = ren[int(t0 * SR) - SR // 20:int((t0 + HOLD + GAP) * SR)]
            e, r = e[onset(e):], r[onset(r):]
            n = min(len(e), len(r))
            e, r = e[:n], r[:n]
            if n < SR:
                continue
            lvl = 10 * np.log10(np.mean(r[:SR // 2] ** 2) + 1e-30) - 10 * np.log10(np.mean(e[:SR // 2] ** 2) + 1e-30)
            s0 = bands(r) - bands(e)
            s1 = bands(r[SR // 2:]) - bands(e[SR // 2:])
            ok0, ok1 = bands(e) > bands(e).max() - 50, bands(e[SR // 2:]) > bands(e[SR // 2:]).max() - 50
            sh0 = float(np.sqrt(np.mean((s0[ok0] - s0[ok0].mean()) ** 2)))
            sh1 = float(np.sqrt(np.mean((s1[ok1] - s1[ok1].mean()) ** 2))) if ok1.any() else np.nan
            ce, cr = curve(e), curve(r)
            m = ce > ce.max() - 50
            env = float(np.mean(np.abs((cr - ce)[m] - (cr - ce)[m][:10].mean()))) if m.sum() > 10 else np.nan
            rows.append((t['program'], t['name'], key, vel, lvl, sh0, sh1, env))
    lv = np.array([r[4] for r in rows])
    off = np.median(lv)
    print(f'common level offset (SF2 - module): {off:+.1f} dB (removed)')
    print('prog name           key vel   level  spec0-0.25s  spec0.5-1s  envelope (dB)')
    for p, n, k, v, l, a0, a1, en in rows:
        print(f'{p:4d} {n[:14]:14s} {k:3d} {v:3d}  {l - off:+6.1f}  {a0:8.2f}  {a1:8.2f}  {en:8.2f}')
    arr = np.array([(r[4] - off, r[5], r[6], r[7]) for r in rows], float)
    print('median |level| %.2f  spec %.2f / %.2f  env %.2f' % tuple(np.nanmedian(np.abs(arr), axis=0)))


if __name__ == '__main__':
    main()
