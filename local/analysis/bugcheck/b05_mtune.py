#!/usr/bin/env python3
"""不具合候補 #5: 0C 10 00 (パネルの M.Tune) が GS リセットで戻らない、を実機で確かめる (2026-12-16)。
見込み: 0C 10 00 はパネルの保存値で、GS リセット / GM On はこの値を 40 00 00 (GS のマスター・チューン) に書き戻す (tools/rom/make_domino_definition.py の注記)。
ch1 Ocarina (PC 79) の A4 (鍵 69) を 6 回鳴らし、各回の高さ (セント、440 Hz 基準) を出す:
  1 0C 10 00 = +100 セント   2 GS リセットのあと   3 40 00 00 = 0 セント   4 GS リセットのあと   5 0C 10 00 = 0   6 GS リセットのあと
最後に 0C 10 00 = 0 に戻す。値は 0.1 セント単位、中央 0x400 の 4 ニブル。
    local/venv/bin/python local/analysis/bugcheck/b05_mtune.py [emu|hw|both]"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
def nib(v):
    return [(v >> 12) & 15, (v >> 8) & 15, (v >> 4) & 15, v & 15]
STEPS = [('0C 10 00 = +100', [gs([0x0c, 0x10, 0], nib(0x400 + 1000))]),
         ('GS リセット', [GSRESET]),
         ('40 00 00 = 0', [gs([0x40, 0, 0], nib(0x400))]),
         ('GS リセット', [GSRESET]),
         ('0C 10 00 = 0', [gs([0x0c, 0x10, 0], nib(0x400))]),
         ('GS リセット', [GSRESET])]
EXPECT = [100, 100, 0, 100, 0, 0]
def song(path):
    tr = Track(); t = 0.2
    tr.at(t, GSRESET); t += 0.3
    for m in DRY: tr.at(t, m)
    for name, msgs in STEPS:
        t += 0.3
        for m in msgs: tr.at(t, m)
        t += 0.3
        for m in DRY: tr.at(t, m)           # GS リセットのあとも乾いた音に
        tr.at(t, [0xc0, 79]); t += 0.2
        tr.at(t, [0x90, 69, 100]); t += 0.8
        tr.at(t, [0x80, 69, 0]); t += 0.6
    tr.at(t, gs([0x0c, 0x10, 0], nib(0x400)))
    write_smf(path, [tr]); return t + 0.5
def measure(x, tag):
    ch = chunks(x)
    if len(ch) != len(STEPS):
        print(f'{tag}: 音の塊が {len(ch)} 個 (期待 {len(STEPS)})'); return None
    out = []
    for (a, b) in ch:
        f = f0(x[a + 3200:a + 3200 + 16000]); out.append(1200 * np.log2(f / 440))
    return out
if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'both'
    os.makedirs(W, exist_ok=True); mid = os.path.join(W, 'b05.mid'); T = song(mid)
    res = {}
    if mode in ('emu', 'both'): res['エミュ'] = measure(render_emu(mid, os.path.join(W, 'b05_emu.npy'), ROMS153), 'エミュ')
    if mode in ('hw', 'both'): res['実機'] = measure(render_hw(mid, os.path.join(W, 'b05_hw.npy'), T + 4), '実機')
    print(f'{"段":18s} {"見込み":>6s} ' + ' '.join(f'{k:>8s}' for k in res))
    for i, (name, _) in enumerate(STEPS):
        print(f'{i+1} {name:16s} {EXPECT[i]:+6d} ' + ' '.join(f'{(v[i] if v else float("nan")):+8.1f}' for v in res.values()))
