#!/usr/bin/env python3
"""インサーションエフェクトの各タイプのあと、出力がデジタルの無音に戻るか (#14 / #37 の類の EFX の残り)。
65 の EFX タイプ (データ ROM の名前の表) のそれぞれで、tools/common/sc8850_stimulus.py の共通の刺激 (実機での
tools/hwtest/sc8850_hwtest_tail.py と同じメッセージと時刻: GS リセット、タイプ、パート 1 を EFX へ、センド 0、
和音、離鍵、メッセージごとに 50 ms あける) を送り、続けて TAIL 秒の無音。エミュの生の出力
(24 ビット) の最後の 10 秒について、0 でない標本の割合、平均 (DC) と rms (LSB 単位)、出力が最後に動いた時刻を出す。

    local/venv/bin/python tools/bughunt/sc8850_efx_silence.py ROMDIR OUT.json [--tail 30] [--jobs 8] [--only 0121,...] [--sys0]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_efx_tables as T  # noqa: E402
import sc8850_stimulus as S  # noqa: E402

SR = 32000


def job(roms, t, tail, sys0=False, seed=0):
    """共通の刺激 (tools/common/sc8850_stimulus.py: 実機の sysexio の時刻、メッセージごとに 50 ms あける)"""
    lines = ['wait 32000'] + S.emu_lines(S.efx_tail(efx_type=t, seed=seed, sys0=sys0), 'midip 0') + [f'wait {int(tail * SR)}']
    d = tempfile.mkdtemp()
    raw = os.path.join(d, 'a.raw')
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(d, 't'), raw], input='\n'.join(lines) + '\n', text=True,
                   capture_output=True)
    a = np.round(np.fromfile(raw, np.float32).reshape(-1, 2).astype(np.float64) * 2 ** 23)
    end = a[-10 * SR:]
    nz = np.nonzero(np.any(a != 0, axis=1))[0]
    off = len(a) / SR - tail                       # 離鍵 (最後のノートオフ + 50 ms) の、生の出力の頭からの秒
    return dict(nonzero=float((end != 0).mean()), mean=[float(end[:, 0].mean()), float(end[:, 1].mean())],
                rms=float(np.sqrt((end ** 2).mean())), last_move=float(nz[-1] / SR - off) if len(nz) else None,
                tail=tail)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('roms')
    ap.add_argument('out')
    ap.add_argument('--tail', type=float, default=30)
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--only')
    ap.add_argument('--seed', type=int, default=0, help='stimulus variant 0-11 (tools/common/sc8850_stimulus.SEEDS)')
    ap.add_argument('--sys0', action='store_true', help='reverb / chorus / delay levels 0 (40 01 33 / 3A / 58)')
    a = ap.parse_args()
    types = T.rom_types()
    if a.only:
        types = [t for t in types if '%04x' % t[0] in a.only.split(',')]
    with ThreadPoolExecutor(a.jobs) as ex:
        res = list(ex.map(lambda t: (t, job(a.roms, t[0], a.tail, a.sys0, a.seed)), types))
    out = {}
    for (t, name), r in res:
        out['%04x' % t] = dict(name=name, **r)
        flag = 'INVALID' if r['last_move'] is None else 'ok' if r['nonzero'] == 0 else 'RESIDUAL'
        lm = '音がまったく出ない' if r['last_move'] is None else '無音にならない' if r['nonzero'] else \
            f"{r['last_move']:.1f} 秒から無音"
        print(f"{t:04x} {name:16s} {flag:8s} nonzero {r['nonzero']:.3f} mean {r['mean'][0]:+.1f}/{r['mean'][1]:+.1f} rms {r['rms']:.1f}  {lm}")
    json.dump(out, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
