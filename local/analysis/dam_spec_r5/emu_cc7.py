#!/usr/bin/env python3
"""CC1 に割り当てたコントローラーでの音量の上乗せ (40 1x 1F・40 2x 42) を SC-8850 のエミュで測る。

    local/venv/bin/python local/analysis/dam_spec_r5/emu_cc7.py [--stock] [場合 ...]

03-SC-R5 で測ったのと同じ手順 (システム・モード 00 → GS リセット → 設定 → PC 80 → CC → 鍵 60 を 600 ms)。
メッセージごとに 50 ms あける (sysexio と同じ)。既定は改造版 (Build 0146 + データ ROM d0003)、--stock で純正。
"""
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/tools/common')
import xp_probe as X  # noqa: E402

SR = 32000
STOCK = f'{R}/local/rom/stock'
BUILD = f'{R}/local/builds/build146/R01678145_custom_b0146.bin'
DATA = f'{R}/local/builds/xgdata/sc8850_data_d0003.bin'
CASES = {'既定': [], '1F=07 42=7F': [(0x11, 0x1f, 7), (0x21, 0x42, 0x7f)], '1F=07 42=5E': [(0x11, 0x1f, 7), (0x21, 0x42, 0x5e)],
         '1F=07 42=40': [(0x11, 0x1f, 7), (0x21, 0x42, 0x40)], '1F=0B 42=7F (CC11)': [(0x11, 0x1f, 0x0b), (0x21, 0x42, 0x7f)]}
VALUES = (0x7f, 0x64, 0x40, 0x20, 0x00)
R5 = {'既定': (-31.6, -35.7, -43.5, -55.6), '1F=07 42=7F': (-25.2, -30.4, -39.7, -53.2), '1F=07 42=5E': (-27.6, -32.6, -41.4, -54.4),
      '1F=07 42=40': (-31.1, -35.3, -43.0, -55.1), '1F=0B 42=7F (CC11)': (-29.2, -34.4, -43.6, -57.4)}


def roms(stock):
    """エミュに渡す ROM の置き場 (改造版はプログラム ROM とデータ ROM を差し替える)"""
    if stock:
        return STOCK
    d = tempfile.mkdtemp()
    for n in ('boot', 'wave', 'wave_chip1', 'wave_chip2'):
        os.symlink(f'{STOCK}/sc8850_{n}.bin', f'{d}/sc8850_{n}.bin')
    os.symlink(BUILD, f'{d}/sc8850_program.bin')
    os.symlink(DATA, f'{d}/sc8850_data.bin')
    return d


def take(rdir, setup, v, cc):
    s = X.Script()
    s.lines.append('writes 0')
    s.wait(1.0)
    msgs = [bytes.fromhex('f0 41 10 42 12 00 00 7f 00 01 f7')], [X.gs([0x40, 0, 0x7f], [0])]
    seq = [(msgs[0][0], 0.3), (msgs[1][0], 0.3)]
    seq += [(X.gs([0x40, a, b], [c]), 0) for a, b, c in setup]
    seq += [(None, 0.1), (bytes([0xc0, 0x50]), 0), (bytes([0xb0, cc, v]), 0.1), (bytes([0x90, 60, 0x64]), 0.6), (bytes([0x80, 60, 0]), 0.3)]
    for m, w in seq:
        if m is not None:
            s.midi(m)
            s.wait(0.05)
        if w:
            s.wait(w)
    s.wait(1.0)
    tmp = tempfile.mkdtemp()
    raw = f'{tmp}/a.raw'
    subprocess.run([X.DRIVER, rdir, X.WAVE, f'{tmp}/t', raw], input='\n'.join(s.lines) + '\n', text=True, check=True, capture_output=True)
    a = np.fromfile(raw, np.float32).reshape(-1, 2)
    m = a.mean(1)
    h = SR // 50
    rms = np.array([np.sqrt(np.mean(m[i:i + h] ** 2)) for i in range(0, len(m) - h, h)])
    on = np.where(20 * np.log10(rms + 1e-12) > -90)[0]
    if not len(on):
        return -999.0
    seg = m[on[0] * h:(on[-1] + 1) * h]
    return 20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-12)


if __name__ == '__main__':
    stock = '--stock' in sys.argv
    names = [a for a in sys.argv[1:] if a != '--stock'] or list(CASES)
    rdir = roms(stock)
    jobs = [(n, v) for n in names for v in VALUES]
    with ThreadPoolExecutor(8) as ex:
        got = dict(zip(jobs, ex.map(lambda j: take(rdir, CASES[j[0]], j[1], 11 if '0B' in j[0] else 7), jobs)))
    base = {v: got.get(('既定', v)) for v in VALUES}
    print('純正' if stock else '改造版 (Build 0146 + d0003)', '  CC = 127/100/64/32/0 の音量 (dB)、[既定との差 / 03-SC-R5 の既定との差]')
    for n in names:
        row = []
        for i, v in enumerate(VALUES):
            x = got[(n, v)]
            d = f'{x - base[v]:+.1f}' if base[v] is not None and x > -900 and base[v] > -900 else '--'
            r = f'{R5[n][i] - R5["既定"][i]:+.1f}' if i < 4 else '--'
            row.append(f'{x:6.1f} [{d}/{r}]')
        print(f'{n:20s}', ' '.join(row))
