#!/usr/bin/env python3
"""22 (表示しない) で書き換えた中身が、21 を送る前に液晶に出てしまうかをエミュで見る。
画像 A を出す → B への差分を全部 22 で送り 0.3 秒待って液晶 → 空の 21 → 液晶。"""
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for p in ('tools', 'tools/common', 'tools/custom'):
    sys.path.insert(0, str(HERE.parents[2] / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_ui as U  # noqa: E402
import sc8850_bitmapfx as FX  # noqa: E402


def as22(m):
    body = list(m[5:-2]); body[0] = 0x22
    return bytes(list(m[:5]) + body + [(128 - sum(body)) & 0x7f, 0xF7])


imgs = np.load(HERE / 'work' / 'badapple_lcd.npy')
A, B = FX.pack(imgs[1800].tolist()), FX.pack(imgs[1830].tolist())
out = HERE / 'work' / 'hide22'
out.mkdir(exist_ok=True)
L = ['writes 0', 'wait 32000']
for m in FX.frame_messages(None, A):
    L += ['midip 0 ' + ' '.join(f'{x:02x}' for x in m), 'wait 320']
L += ['wait 9600', f'lcd {out}/1_A.pbm']
for m in FX.frame_messages(A, B):
    L += ['midip 0 ' + ' '.join(f'{x:02x}' for x in as22(m)), 'wait 320']
L += ['wait 9600', f'lcd {out}/2_after22.pbm']
for m in FX.frame_messages(B, B):
    L += ['midip 0 ' + ' '.join(f'{x:02x}' for x in m)]
L += ['wait 9600', f'lcd {out}/3_after21.pbm']
subprocess.run([X.DRIVER, X.ROMS, X.WAVE, str(out / 'trace')], input='\n'.join(L) + '\n', text=True, capture_output=True)
a = lambda b: np.array([FX.row_dots(b, y) for y in range(64)], bool)
for n in ('1_A', '2_after22', '3_after21'):
    lcd = U.pbm(str(out / f'{n}.pbm'))
    print(n, 'A との差', int((lcd != a(A)).sum()), ' B との差', int((lcd != a(B)).sum()))
