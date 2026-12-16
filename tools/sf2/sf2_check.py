#!/usr/bin/env python3
"""Plays a SoundFont preset with FluidSynth and compares it note by note with takes
recorded from the module (a "full" mode tone directory: kKKK_vVVV.wav for every note).

    local/venv/bin/python tools/sf2/sf2_check.py local/piano1.sf2 local/samples/8850Map/000-004-001 \
        --bank 0 --program 0 --hold 2.5

Per note: level (RMS of the first 0.5 s, after one offset for the whole set), spectrum
(harmonic-axis distance of the first 0.25 s) and envelope (mean level difference while
the take is within 60 dB of its peak, up to 1.5 s after note-off).
"""
import argparse
import glob
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sample_analysis import harmonic_spectrum, load  # noqa: E402

SR = 32000


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(out)


def write_midi(path, notes, bank, lsb, program, drum, hold, gap, holds=None):
    """Type 0, 960 ticks per second (division 480, 120 bpm). holds: per-note hold (s), e.g. the
    take's own (planned takes are released adaptively), else `hold`."""
    ch = 9 if drum else 0
    ev = [(0, bytes([0xB0 | ch, 0, bank])), (0, bytes([0xB0 | ch, 32, lsb])), (0, bytes([0xC0 | ch, program])),
          (0, bytes([0xB0 | ch, 7, 127])), (0, bytes([0xB0 | ch, 11, 127])),
          (0, bytes([0xB0 | ch, 91, 0])), (0, bytes([0xB0 | ch, 93, 0]))]
    t = 960
    starts = []
    for k, v in notes:
        h = (holds or {}).get((k, v), hold)
        ev.append((t, bytes([0x90 | ch, k, v])))
        ev.append((t + int(h * 960), bytes([0x80 | ch, k, 0])))
        starts.append(t / 960)
        t += int((max(h, hold) + gap) * 960)
    ev.sort(key=lambda e: e[0])
    body, last = b'', 0
    for tick, data in ev:
        body += vlq(tick - last) + data
        last = tick
    body += vlq(960) + b'\xff\x2f\x00'
    with open(path, 'wb') as f:
        f.write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480))
        f.write(b'MTrk' + struct.pack('>I', len(body)) + body)
    return starts


def rms_db(x):
    return 10 * np.log10(np.mean(x ** 2) + 1e-30)


def curve(x, n):
    m = len(x) // n
    return 10 * np.log10((x[:m * n] ** 2).sum(axis=1).reshape(m, n).mean(axis=1) + 1e-30)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('sf2')
    ap.add_argument('takes')
    ap.add_argument('--bank', type=int, default=0)
    ap.add_argument('--lsb', type=int, default=0)
    ap.add_argument('--program', type=int, default=0)
    ap.add_argument('--drum', action='store_true')
    ap.add_argument('--hold', type=float, default=2.5)
    ap.add_argument('--gap', type=float, default=3.0)
    ap.add_argument('--fmax', type=float, default=11000,
                    help='compare spectra up to here: FluidSynth at 32 kHz closes its default filter near 14 kHz')
    a = ap.parse_args()

    takes = {}
    for f in glob.glob(os.path.join(a.takes, 'k*_v*.wav')):
        m = re.search(r'k(\d+)_v(\d+)\.wav$', f)
        takes[(int(m.group(1)), int(m.group(2)))] = f
    notes = sorted(takes)
    # planned takes were released adaptively: play each note for as long as its take was held
    holds = {}
    for kv, f in takes.items():
        side = f[:-4] + '.json'
        if os.path.exists(side):
            holds[kv] = json.load(open(side)).get('hold', a.hold)
    tmp = tempfile.mkdtemp()
    mid, out = os.path.join(tmp, 'check.mid'), os.path.join(tmp, 'render.wav')
    starts = write_midi(mid, notes, a.bank, a.lsb, a.program, a.drum, a.hold, a.gap, holds)
    subprocess.run(['fluidsynth', '-ni', '-g', '1.0', '-r', str(SR), '-R', '0', '-C', '0', '-O', 'float', '-T', 'wav',
                    '-F', out, a.sf2, mid], check=True, capture_output=True)
    rsr, render = wavfile.read(out)
    assert rsr == SR, rsr
    render = render.astype(np.float64)

    n20 = SR // 50
    rows = []
    for (k, v), t0 in zip(notes, starts):
        truth = load(takes[(k, v)])
        peak = np.abs(truth).max()
        on_t = int(np.argmax(np.abs(truth).max(axis=1) > peak * 1e-2))
        h = holds.get((k, v), a.hold)
        seg = render[int(t0 * SR) - SR // 10:int((t0 + max(h, a.hold) + a.gap) * SR)]
        rp = np.abs(seg).max()
        if rp <= 0:
            rows.append((k, v, None, None, None))
            continue
        on_r = int(np.argmax(np.abs(seg).max(axis=1) > rp * 1e-2))
        tr, rr = truth[on_t:], seg[on_r:]
        lvl = rms_db(rr[:SR // 2]) - rms_db(tr[:SR // 2])
        d = harmonic_spectrum(rr, k, SR, fmax=a.fmax) - harmonic_spectrum(tr, k, SR, fmax=a.fmax)
        spec = float(np.sqrt(np.nanmean(d * d)))
        length = int((h + 1.5) * SR)
        ct, cr = curve(tr[:length], n20), curve(rr[:length], n20)
        m = min(len(ct), len(cr))
        ok = ct[:m] > ct[:m].max() - 60
        env = float(np.mean(np.abs((cr[:m] - ct[:m])[ok] - lvl))) if ok.any() else None
        rows.append((k, v, lvl, spec, env))

    lv = np.array([r[2] for r in rows if r[2] is not None])
    offset = np.median(lv)
    print(f'{len(rows)} notes; overall level offset {offset:+.1f} dB (removed below)\n')
    vels = sorted({v for _, v in notes})
    print('key ' + ''.join(f'  v{v:<3d} lvl/spec/env ' for v in vels))
    by = {(r[0], r[1]): r for r in rows}
    for k in sorted({k for k, _ in notes}):
        line = f'{k:3d} '
        for v in vels:
            r = by.get((k, v))
            if r and r[2] is not None:
                line += f'  {r[2] - offset:+5.1f} {r[3]:4.1f} {r[4]:4.1f}      '
            else:
                line += '       -                '
        print(line)
    print('\nper velocity: level error median (dB), spectrum median, envelope median')
    for v in vels:
        rs = [r for r in rows if r[1] == v and r[2] is not None]
        print(f'  v{v}: level {np.median([r[2] for r in rs]) - offset:+.1f}  spectrum {np.median([r[3] for r in rs]):.2f}'
              f'  envelope {np.median([r[4] for r in rs if r[4] is not None]):.2f}')
    worst = sorted((r for r in rows if r[2] is not None), key=lambda r: -abs(r[2] - offset))[:5]
    print('largest level errors:', [(r[0], r[1], round(r[2] - offset, 1)) for r in worst])


if __name__ == '__main__':
    main()
