#!/usr/bin/env python3
"""Regression check of a custom program image against a reference build in the emulator, before it goes to the
hardware. Each ROM directory is a copy of the ROM set (symlinks) whose sc8850_program.bin is the build to test.

  1. equivalence: the multi-part phrase of tools/custom/sc8850_speedtest.py must give the same XP register writes, same
     values in the same order (SH-side changes may move them in time), and no CPU exception;
  2. songs (local/hwtest test SMFs and demo songs): peak, octave-band levels over the whole render (difference
     against the reference, dB) and the largest sample in the last second of the tail (idle silence; the DC fix
     makes it exactly 0 for the test songs).

    local/venv/bin/python tools/custom/sc8850_build_check.py REF_ROMS NEW_ROMS [--songs a.mid ...] [--tail 6]
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
from sc8850_speedtest import EQUIV  # noqa: E402

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
HW = os.path.join(ROOT, 'local', 'hwtest')
SONGS = [os.path.join(HW, f) for f in ('SC8850_GTR_MULTI3_DELAY.mid', 'SC8850_REVERB_TIME.mid', 'SC8850_SERV_RATE.mid')]
BANDS = [(20, 63), (63, 250), (250, 1000), (1000, 4000), (4000, 15000)]


def drive(roms, lines, audio=False, env=None):
    tmp = tempfile.mkdtemp()
    tr, raw = os.path.join(tmp, 't'), os.path.join(tmp, 'a.raw')
    p = subprocess.run([X.DRIVER, roms, X.WAVE, tr] + ([raw] if audio else []), input='\n'.join(lines) + '\n',
                       text=True, capture_output=True, env=dict(os.environ, XPTRACE_EXC='1', **(env or {})))
    exc = [x for x in p.stderr.splitlines() if x.startswith('X ')]
    return tr, (np.fromfile(raw, np.float32).reshape(-1, 2) if audio else None), exc


def equiv(roms):
    tr, _, exc = drive(roms, EQUIV)
    return [x.split(None, 1)[1] for x in open(tr).read().splitlines()], exc


def song(roms, path, tail):
    _, a, exc = drive(roms, S.script(path, tail).lines, audio=True)
    m = a.mean(1)
    spec = np.abs(np.fft.rfft(m)) ** 2
    f = np.fft.rfftfreq(len(m), 1 / 32000)
    bands = [10 * np.log10(spec[(f >= lo) & (f < hi)].sum() + 1e-30) for lo, hi in BANDS]
    return dict(peak=float(np.abs(a).max()), bands=bands, idle=float(np.abs(a[-32000:]).max()), exc=exc, n=len(a))


def db(x):
    return 20 * np.log10(max(x, 1e-12))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('ref')
    ap.add_argument('new')
    ap.add_argument('--songs', nargs='*', default=SONGS)
    ap.add_argument('--tail', type=float, default=6.0)
    a = ap.parse_args()
    with ThreadPoolExecutor(8) as ex:
        eq = {r: ex.submit(equiv, r) for r in (a.ref, a.new)}
        sg = {(r, s): ex.submit(song, r, s, a.tail) for r in (a.ref, a.new) for s in a.songs}
        (w0, x0), (w1, x1) = eq[a.ref].result(), eq[a.new].result()
        same = w0 == w1
        print(f'equivalence: XP writes {len(w0)} / {len(w1)}, same values in order: {same}; exceptions {len(x0)} / {len(x1)}')
        ok = same and not x1
        for s in a.songs:
            r0, r1 = sg[(a.ref, s)].result(), sg[(a.new, s)].result()
            diff = max(abs(p - q) for p, q in zip(r0['bands'], r1['bands']))
            print(f'{os.path.basename(s)}: peak {db(r0["peak"]):.2f} / {db(r1["peak"]):.2f} dBFS, band diff max {diff:.3f} dB, '
                  f'last-second max {r0["idle"]:.3g} / {r1["idle"]:.3g}, exceptions {len(r0["exc"])} / {len(r1["exc"])}')
            ok = ok and not r1['exc'] and diff < 0.5 and r1['idle'] <= r0['idle'] * 1.12 + 1e-6
    print('OK' if ok else 'CHECK')


if __name__ == '__main__':
    main()
