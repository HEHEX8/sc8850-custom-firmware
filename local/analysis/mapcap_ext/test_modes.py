#!/usr/bin/env python3
"""機種の上限 (30 11 00 v) が、GS・GM・XG のどのモードで効くかをエミュで調べる (第 117 回、2026-12-15)。
仕様 (ユーザー): GS はもちろん GM でも効く。XG では効かない (下位機種の実際の挙動が不明なため)。
モードごとに、上限 SC-55 (v = 1) と上限なし (v = 4) で同じ音を鳴らし、差 (dB) を出す。差が大きければ効いている。
GS の基準 (CC#32 = 1、SC-55 マップ) との差も出す。
    SC8850_ROMS=<0152 以降の像> local/venv/bin/python local/analysis/mapcap_ext/test_modes.py"""
import os, subprocess, sys, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_cmd as T
X = T.X
MODES = {
    'GS リセット': 'f0 41 10 42 12 40 00 7f 00 41 f7',
    'GM1 System On': 'f0 7e 7f 09 01 f7',
    'GM2 System On': 'f0 7e 7f 09 03 f7',
    'XG System On': 'f0 43 10 4c 00 00 7e 00 f7',
}
# (名前, 鳴らし方の行)。GM / XG では CC#32 を送らない曲が普通なので、PC だけと、CC#0/32 つきの両方
PLAYS = {
    'PC 0 だけ': ['midi c0 00'],
    'CC#0=0 CC#32=0 PC 0': ['midi b0 00 00', 'midi b0 20 00', 'midi c0 00'],
    'PC 0 だけ (ch10 ドラム、鍵 38)': ['midi c9 00'],
    'PC 48 Strings だけ': ['midi c0 30'],
}
def render(mode, cap, play, drum=False):
    note = ['midi 99 26 64', 'wait 16000', 'midi 89 26 00'] if drum else ['midi 90 3c 64', 'wait 16000', 'midi 80 3c 00']
    lines = ['writes 0', 'wait 3200', f'midi {T.mapset(cap)}', 'wait 3200', f'midi {MODES[mode]}', 'wait 32000'] + play + ['wait 3200'] + note + ['wait 8000']
    tmp = tempfile.mkdtemp(); raw = os.path.join(tmp, 'a.raw')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), raw], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    return np.fromfile(raw, np.float32).reshape(-1, 2)[-int(0.9 * 32000):].astype(float)
def d(x, y):
    return 20 * np.log10(np.sqrt(((x - y) ** 2).mean()) / (np.sqrt((y ** 2).mean()) + 1e-20) + 1e-12)
if __name__ == '__main__':
    ref55 = render('GS リセット', 4, ['midi b0 00 00', 'midi b0 20 01', 'midi c0 00'])
    ref55s = render('GS リセット', 4, ['midi b0 00 00', 'midi b0 20 01', 'midi c0 30'])
    for mode in MODES:
        for pname, play in PLAYS.items():
            drum = 'ドラム' in pname
            a1, a4 = render(mode, 1, play, drum), render(mode, 4, play, drum)
            ref = ref55s if 'Strings' in pname else ref55
            extra = '' if drum else f'   上限 55 と GS の SC-55 マップの差 {d(a1, ref):6.1f} dB'
            print(f'{mode:14s} {pname:28s} 上限 55 と上限なしの差 {d(a1, a4):6.1f} dB (音量 {20*np.log10(np.sqrt((a4**2).mean())+1e-20):6.1f} dBFS){extra}')
