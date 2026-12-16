#!/usr/bin/env python3
"""機種の上限 (TONE MAP-0 NUMBER、パートの +0x416) を外の SysEx で書けるか、何で消えるかをエミュで調べる (第 117 回、2026-12-15)。
像は SC8850_ROMS で選ぶ (既定は純正。改造版は local/analysis/calib_tva/README.md の作り方で)。
場面ごとに xptrace を走らせ、最後に RAM を書き出して、パート A01 / A10 / B01 / D16 の +0x415 (LSB の欄) と +0x416 (TONE MAP-0) を出す。
    SC8850_ROMS=... local/venv/bin/python local/analysis/mapcap_ext/probe.py"""
import os, struct, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'tools', 'common')); sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'tools'))
import xp_probe as X
def gs(addr, data, dev=0x10):
    body = list(addr) + list(data); s = (128 - sum(body) % 128) % 128
    return 'f0 41 %02x 42 12 ' % dev + ' '.join('%02x' % b for b in body + [s]) + ' f7'
GSRESET = gs([0x40, 0x00, 0x7f], [0x00])
MODE1 = gs([0x00, 0x00, 0x7f], [0x01])     # モード 01 (ダブル・モジュール)
MODE0 = gs([0x00, 0x00, 0x7f], [0x00])     # モード 00 (シングル)
def map0(part_blk, v): return gs([0x40, 0x40 | part_blk, 0x01], [v])   # 40 4x 01 = TONE MAP-0 NUMBER (x = 1..9,0,a..f の GS のブロック、40 4x 00 は TONE MAP NUMBER = CC#32)
W = 'wait 16000'
SCENES = {
    '既定 (GS リセットだけ)': [f'midi {GSRESET}', W],
    'A01 に MAP-0 = 1': [f'midi {GSRESET}', W, f'midi {map0(1, 1)}', W],
    '… のあと GS リセット': [f'midi {GSRESET}', W, f'midi {map0(1, 1)}', W, f'midi {GSRESET}', W],
    '… のあと モード 00': [f'midi {GSRESET}', W, f'midi {map0(1, 1)}', W, f'midi {MODE0}', W],
    '… のあと モード 01': [f'midi {GSRESET}', W, f'midi {map0(1, 1)}', W, f'midi {MODE1}', W],
    '… のあと CC#0/32/PC': [f'midi {GSRESET}', W, f'midi {map0(1, 1)}', W, 'midi b0 00 00', 'midi b0 20 04', 'midi c0 00', W],
    'ポート B (midip 1) で A01 に MAP-0 = 1': [f'midi {GSRESET}', W, f'midip 1 {map0(1, 1)}', W],
    '全パート 40 4x 01 を 16 通 (ポート A)': [f'midi {GSRESET}', W] + [f'midi {map0(b, 1)}' for b in list(range(1, 10)) + [0] + list(range(10, 16))] + [W],
}
PARTS = {'A01': 1, 'A10': 0, 'B01': 17, 'D16': 63}
if __name__ == '__main__':
    for name, lines in SCENES.items():
        tmp = tempfile.mkdtemp(); ram = os.path.join(tmp, 'ram.bin')
        subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), os.path.join(tmp, 'a.raw')],
                       input='\n'.join(['writes 0', 'wait 3200'] + lines + [f'dumpram {ram}']) + '\n', text=True, capture_output=True, check=True)
        r = open(ram, 'rb').read()
        base = struct.unpack('>I', r[0x52850:0x52854])[0] - 0x01000000
        vals = ' '.join(f'{p} {r[base + 0x450 * i + 0x415]}/{r[base + 0x450 * i + 0x416]}' for p, i in PARTS.items())
        print(f'{name:36s} (LSB の欄 / MAP-0) {vals}')
