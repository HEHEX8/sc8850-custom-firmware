#!/usr/bin/env python3
"""補足のうち音で確かめるもの (EQ・挿し込みエフェクトのかけ先、ドラムの番号 53、モード 01 のポート B) を 03-SC-R5 で録る。

    local/venv/bin/python local/analysis/dam_spec_r5/au.py [試験名 ...]

1 つの場合ごとに I2S の録音 (03-SC-R5 Capture) を rec/名前.wav に取り、数字を並べる。
"""
import os
import subprocess
import sys
import time

import numpy as np
from scipy.io import wavfile

R = os.path.abspath(__file__).split('/local/')[0]
HERE = os.path.dirname(os.path.abspath(__file__))
OUT = {'A': '03-SC-R5 Capture MIDI Out 1', 'B': '03-SC-R5 Capture MIDI Out 2'}
REC = '03-SC-R5 Capture'
INIT = ['f0 41 10 42 12 00 00 7f 00 01 f7', 'wait:300', 'dt1:40 00 7f:00', 'wait:300']


def take(name, steps, secs):
    """steps = [(ポート, [命令…]), …] を順に送りながら録る"""
    os.makedirs(f'{HERE}/rec', exist_ok=True)
    wav = f'{HERE}/rec/{name}.wav'
    r = subprocess.Popen([f'{R}/local/bin/audiorec', REC, str(secs), wav],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.5)
    for port, cmds in steps:
        subprocess.run([f'{R}/local/bin/sysexio', OUT[port]] + cmds, capture_output=True, timeout=60)
    r.wait()
    sr, a = wavfile.read(wav)
    a = a.astype(float) / (2**31 if a.dtype == np.int32 else 2**15 if a.dtype == np.int16 else 1)
    return sr, a


def loud(sr, a, db=-50):
    """鳴っている区間 (左右の和、20 ms ごとの音量が db より大きい所) を返す"""
    m = a.mean(1)
    h = sr // 50
    rms = np.array([np.sqrt(np.mean(m[i:i + h] ** 2)) for i in range(0, len(m) - h, h)])
    on = np.where(20 * np.log10(rms + 1e-12) > db)[0]
    if not len(on):
        return m[:0], rms[:0]
    return m[on[0] * h:(on[-1] + 1) * h], rms[on[0]:on[-1] + 1]


def bands(sr, m, edges=(100, 500, 2000, 4000, 8000, 15000)):
    s = np.abs(np.fft.rfft(m * np.hanning(len(m)))) ** 2
    f = np.fft.rfftfreq(len(m), 1 / sr)
    return [10 * np.log10(s[(f >= lo) & (f < hi)].sum() + 1e-20) for lo, hi in zip(edges, edges[1:])]


def level(m):
    return 20 * np.log10(np.sqrt(np.mean(m ** 2)) + 1e-12) if len(m) else -999


def note(ch, key, ms, vel=0x64):
    return [f'{0x90 | ch:02x} {key:02x} {vel:02x}', f'wait:{ms}', f'{0x80 | ch:02x} {key:02x} 00', 'wait:300']


def t_eq():
    """全体の EQ の高音 +12 dB で、A1 の EQ ON / OFF の差"""
    base = INIT + ['dt1:40 02 03:4c', 'wait:100', 'c0 00']
    for nm, extra in (('eq_on', []), ('eq_off', ['dt1:40 41 20:00', 'wait:100'])):
        sr, a = take(nm, [('A', base + extra + note(0, 84, 1200))], 4)
        m, _ = loud(sr, a)
        print(nm, '音量', f'{level(m):.1f}', '帯域', ' '.join(f'{x:.1f}' for x in bands(sr, m)))


def t_efx():
    """挿し込みエフェクト Tremolo (01 25) で、A1 の PART EFX ASSIGN の差 (20 ms ごとの音量の揺れ)"""
    base = INIT + ['dt1:40 03 00:01 25', 'wait:200', 'c0 30']
    for nm, extra in (('efx_off', []), ('efx_on', ['dt1:40 41 22:01', 'wait:100'])):
        sr, a = take(nm, [('A', base + extra + note(0, 72, 2500))], 5)
        m, rms = loud(sr, a)
        mid = rms[len(rms) // 5: len(rms) * 4 // 5]
        print(nm, '音量', f'{level(m):.1f}', '揺れ (標準偏差 / 平均)', f'{mid.std() / mid.mean():.3f}')


def t_kit53():
    """ドラム (A10) で バンク下 02 / 03 の番号 53 と、02 の 0 を比べる (鍵 49 クラッシュ、39 クラップ、36 キック)"""
    seq = sum((note(9, k, 500) for k in (36, 39, 49)), [])
    got = {}
    for nm, sel in (('kit_l2_p53', 'b9 20 02 c9 35'), ('kit_l3_p53', 'b9 20 03 c9 35'),
                    ('kit_l2_p0', 'b9 20 02 c9 00'), ('kit_l3_p0', 'b9 20 03 c9 00')):
        sr, a = take(nm, [('A', INIT + [sel, 'wait:200'] + seq)], 5)
        m, _ = loud(sr, a, -60)
        got[nm] = m
        print(nm, '音量', f'{level(m):.1f}', '帯域', ' '.join(f'{x:.1f}' for x in bands(sr, m)))
    ref = got['kit_l3_p53']
    for nm, m in got.items():
        n = min(len(m), len(ref))
        c = np.corrcoef(np.abs(m[:n]), np.abs(ref[:n]))[0, 1] if n else 0
        print(f'  {nm} と kit_l3_p53 の包絡の相関 {c:.2f}')


def t_mode2():
    """システム・モード 01 の後、ポート B の B1 と ポート A の A1 が鳴るか"""
    for nm, mode in (('mode01', '01 00'), ('mode00', '00 01')):
        steps = [('A', [f'f0 41 10 42 12 00 00 7f {mode} f7', 'wait:500', 'c0 00'] + note(0, 60, 600)),
                 ('B', ['c0 00'] + note(0, 67, 600))]
        sr, a = take(nm, steps, 6)
        m = a.mean(1)
        h = sr // 10
        db = [20 * np.log10(np.sqrt(np.mean(m[i:i + h] ** 2)) + 1e-12) for i in range(0, len(m) - h, h)]
        print(nm, '0.1 秒ごとの音量', ' '.join(f'{x:.0f}' for x in db))
    take('restore', [('A', INIT)], 2)


TESTS = {'eq': t_eq, 'efx': t_efx, 'kit53': t_kit53, 'mode2': t_mode2}

if __name__ == '__main__':
    for n in sys.argv[1:] or TESTS:
        TESTS[n]()
