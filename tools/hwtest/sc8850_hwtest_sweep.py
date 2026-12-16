#!/usr/bin/env python3
"""Hardware sweep (round 91): every EFX type x stimulus through tools/hwtest/sc8850_hwtest_tail.py (the shared stimulus,
USB Part A), one result line per take in OUTDIR/results.txt: 'TYPE SEED sil|RES|INVALID last=... rms=...'. Takes already
in results.txt are skipped (resume after a stop); an INVALID take (the chord never sounded: the module did not answer)
is retaken once. Only the WAVs of residual takes are kept.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_sweep.py OUTDIR [--seeds 0-11] [--only 0157,0402] [--max 25]
"""
import argparse
import os
import re
import subprocess
import sys
import time
import wave

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_efx_tables as T  # noqa: E402

TAIL = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sc8850_hwtest_tail.py')


def tail_rms(path, secs=4):
    w = wave.open(path)
    b = np.frombuffer(w.readframes(w.getnframes()), np.uint8).reshape(-1, 3).astype(np.int32)
    v = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
    v = np.where(v >= 1 << 23, v - (1 << 24), v).reshape(-1, 2)[-secs * 32000:].astype(float)
    return float(np.sqrt((v ** 2).mean())), float((v != 0).mean())


def take(outdir, t, seed, mx):
    wav = os.path.join(outdir, f'efx_{t:04x}_s{seed}.wav')
    r = subprocess.run([sys.executable, TAIL, wav, '--efx-type', f'{t:04x}', '--seed', str(seed), '--max', str(mx)],
                       capture_output=True, text=True)
    line = r.stdout.splitlines()[0] if r.stdout else r.stderr.strip()[-200:]
    if 'INVALID' in line or 'stopped by' not in line:
        return 'INVALID', line, wav
    last = re.search(r'last nonzero ([\d.]+) s', line)
    if 'stopped by silent' in line:
        os.remove(wav)
        return 'sil', f'last={last.group(1) if last else "?"}', wav
    rms, nz = tail_rms(wav)
    return 'RES', f'rms={rms:.2f} nonzero={nz:.3f}', wav


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('outdir')
    ap.add_argument('--seeds', default='0-11')
    ap.add_argument('--only')
    ap.add_argument('--max', type=float, default=25)
    a = ap.parse_args()
    lo, hi = (int(x) for x in a.seeds.split('-')) if '-' in a.seeds else (int(a.seeds), int(a.seeds))
    seeds = range(lo, hi + 1)
    types = [t for t, _ in T.rom_types()]
    if a.only:
        types = [t for t in types if f'{t:04x}' in a.only.split(',')]
    os.makedirs(a.outdir, exist_ok=True)
    res = os.path.join(a.outdir, 'results.txt')
    done = set()
    if os.path.exists(res):
        done = {tuple(l.split()[:2]) for l in open(res) if l.strip() and 'INVALID' not in l}
    t0 = time.time()
    for t in types:
        for s in seeds:
            if (f'{t:04x}', str(s)) in done:
                continue
            for attempt in range(2):
                kind, info, _ = take(a.outdir, t, s, a.max)
                if kind != 'INVALID':
                    break
                time.sleep(5)
            with open(res, 'a') as f:
                f.write(f'{t:04x} {s} {kind} {info}\n')
            print(f'{t:04x} s{s} {kind} {info}  ({(time.time() - t0) / 60:.0f} min)', flush=True)


if __name__ == '__main__':
    main()
