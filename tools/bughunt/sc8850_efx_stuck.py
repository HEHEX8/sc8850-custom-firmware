#!/usr/bin/env python3
"""Which LSP ring cells stay nonzero after an EFX's tail (round 89): the shared stimulus (tools/common/sc8850_stimulus.py,
the hardware's timing), TAIL seconds of silence, then the whole ring read twice 16007 samples apart (prime, so a short cycle does not look still) (xptrace lspring), per stimulus
variant. Prints, per seed, the output's last 10 s (nonzero share / rms) and the nonzero cells (value, '~' when it moved
between the two reads). With --fix "s:y,..." the emulator applies the ideal correction (XPTRACE_LSP_FIXCELLS "s:y[:k]": R[s] += k (2)
at the end of a pass when R[y] < 0) to test a set of cells before writing code for it.

    local/venv/bin/python tools/bughunt/sc8850_efx_stuck.py IMAGE.bin 0111 [--seeds 0,1,2,3] [--fix 06:10,11:11] [--tail 12]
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
import sc8850_stimulus as S  # noqa: E402
import sc8850_bench as BB  # noqa: E402
from lsp_sim import Lsp  # noqa: E402

SR = 32000


def run(roms, t, seed, tail, fix):
    d = tempfile.mkdtemp()
    lines = ['wait 32000'] + S.emu_lines(S.efx_tail(efx_type=t, seed=seed), 'midip 0') + [f'wait {int(tail * SR)}',
             f'lspring {d}/r1', 'wait 16007', f'lspring {d}/r2']   # a prime gap: short periods do not alias to 'still'
    env = dict(os.environ)
    if fix:
        env['XPTRACE_LSP_FIXCELLS'] = fix
    raw = os.path.join(d, 'a.raw')
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(d, 't'), raw], input='\n'.join(lines) + '\n', text=True,
                   capture_output=True, env=env)
    a = np.round(np.fromfile(raw, np.float32).reshape(-1, 2).astype(np.float64) * 2 ** 23)[-10 * SR:]
    r1, _ = Lsp.read_lspring(f'{d}/r1')
    r2, _ = Lsp.read_lspring(f'{d}/r2')
    return dict(nonzero=float((a != 0).mean()), rms=float(np.sqrt((a ** 2).mean())), r1=r1, r2=r2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('efx_type')
    ap.add_argument('--seeds', default='0,1,2,3')
    ap.add_argument('--fix', default='')
    ap.add_argument('--tail', type=float, default=12)
    ap.add_argument('--summary', action='store_true', help='one line: per seed the output (o / X) and moving cells (count, max |value|)')
    a = ap.parse_args()
    roms = BB.emu_roms(a.image)
    seeds = [int(s) for s in a.seeds.split(',')]
    with ThreadPoolExecutor(len(seeds)) as ex:
        res = list(ex.map(lambda s: run(roms, int(a.efx_type, 16), s, a.tail, a.fix), seeds))
    if a.summary:
        def one(s, r):
            mv = [m for m in range(128) if r['r1'][m] != r['r2'][m]]
            big = max((max(abs(r['r1'][m]), abs(r['r2'][m])) for m in mv), default=0)
            return f'{s}:{"X" if r["nonzero"] > 0.001 else "o"}/{len(mv)}/{big}'
        print(' '.join(one(s, r) for s, r in zip(seeds, res)))
        return
    for s, r in zip(seeds, res):
        cells = ' '.join(f'{m:02x}:{r["r2"][m]}{"~" if r["r1"][m] != r["r2"][m] else ""}' for m in range(128)
                         if r['r1'][m] or r['r2'][m])
        print(f'seed {s}: out nonzero {r["nonzero"]:.3f} rms {r["rms"]:.1f} | {cells}')


if __name__ == '__main__':
    main()
