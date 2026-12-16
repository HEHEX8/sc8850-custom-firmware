#!/usr/bin/env python3
"""#27: ドラム・セットの選び直しで Assign Mode (40 1x 14) が決め直されるかを、エミュの RAM (パートの +0x3a1 の下位 2 ビット) で見る (2026-12-16)。
修正 (Build 0156、sc8850_bugfix4.py): 同じキットの選び直しでは決め直さない。キットが変わったとき・初めて・リセットの中は純正どおり。
    SC8850_ROMS=... local/venv/bin/python local/analysis/bugcheck/b27_assign.py"""
import os, sys, subprocess, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'common')); sys.path.insert(0, os.path.join(ROOT, 'tools'))
import xp_probe as X
def gs(a, v):
    body = [0x40, a[0], a[1], v]; return 'f0 41 10 42 12 ' + ' '.join(f'{b:02x}' for b in body) + f' {(128 - sum(body) % 128) % 128:02x} f7'
GSR = 'f0 41 10 42 12 40 00 7f 00 41 f7'; XGON = 'f0 43 10 4c 00 00 7e 00 f7'; GMON = 'f0 7e 7f 09 01 f7'
P10, P11 = 0x10, 0x1a          # 40 10 = パート 10、40 1A = パート 11
CASES = [
    ('GS リセットだけ (初期値)',                     [GSR]),
    ('P10 に 2 → 同じセットの PC',                   [GSR, gs((P10, 0x14), 2), 'c9 00']),
    ('P10 に 2 → 別のセットの PC',                   [GSR, gs((P10, 0x14), 2), 'c9 19']),
    ('P10 に 2 → 別のセット → 元のセット',           [GSR, gs((P10, 0x14), 2), 'c9 19', 'c9 00']),
    ('P10 に 2 → Use For Rhythm を同じ 1 で',        [GSR, gs((P10, 0x14), 2), gs((P10, 0x15), 1)]),
    ('P10 に 2 → GS リセット',                       [GSR, gs((P10, 0x14), 2), GSR]),
    ('P10 に 2 → XG On',                             [GSR, gs((P10, 0x14), 2), XGON]),
    ('P10 に 2 → GM On',                             [GSR, gs((P10, 0x14), 2), GMON]),
    ('P11 を Rhythm に (初めて)',                    [GSR, gs((P11, 0x15), 1)]),
    ('P11 に 2 → Rhythm に (初めて)',                [GSR, gs((P11, 0x14), 2), gs((P11, 0x15), 1)]),
    ('P11 Rhythm → 2 → OFF → Rhythm (同じセット)',   [GSR, gs((P11, 0x15), 1), gs((P11, 0x14), 2), gs((P11, 0x15), 0), gs((P11, 0x15), 1)]),
]
def ram(msgs):
    tmp = tempfile.mkdtemp(); r = os.path.join(tmp, 'r.bin')
    lines = ['writes 0', 'wait 3200'] + sum([[f'midi {m}', 'wait 9600'] for m in msgs], []) + [f'dumpram {r}']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), os.path.join(tmp, 'a.raw')], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    return open(r, 'rb').read()
for name, msgs in CASES:
    m = ram(msgs); base = int.from_bytes(m[0x52850:0x52854], 'big')
    am = [m[base - 0x1000000 + i * 0x450 + 0x3a1] & 3 for i in (0, 10)]
    print(f'  {name:40s} パート 10: {am[0]}  パート 11: {am[1]}')
