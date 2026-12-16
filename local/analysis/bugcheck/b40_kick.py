#!/usr/bin/env python3
"""不具合 #40: GS リセットの直後に鳴り始めた音のエンベロープが、リセットで止まっていた時間ぶん先へ飛ぶ、の修正を確かめる (2026-12-16)。
ch10 にキット (PC = 引数、既定 30 = 0 始まりの値、8850SEQ と同じキット) を選び、鍵 36 を次の形で鳴らす (どれも GS リセットの後に乾いた音にしてから):
  1 GS リセットの 0.5 秒後 (止まっていない、基準)   2 GS リセットの 20 ms 後 (受信が止まっている間に届く)
音の長さ (頂点から −40 dB を最後に超える所まで) と、打点から 30〜55 ms の音量 (基準との比) を出す。修正前は 2 が短く、30〜55 ms が小さい。
    local/venv/bin/python local/analysis/bugcheck/b40_kick.py [emu|hw|both] [PC]"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
PC = int(sys.argv[2]) if len(sys.argv) > 2 else 30
DELAYS = [float(v) for v in os.environ.get("B40_DELAYS", "0.5,0.02,0.5,0.02").split(",")]
def song(path):
    tr = Track(); t = 0.2
    for d in DELAYS:
        tr.at(t, GSRESET)
        tr.at(t + d - 0.001, [0xb9, 0, 0]); tr.at(t + d - 0.001, [0xc9, PC])
        tr.at(t + d, [0x99, 36, 110]); tr.at(t + d + 0.06, [0x89, 36, 0])
        t += d + 1.2
    write_smf(path, [tr]); return t + 0.5
def measure(x, tag):
    ch = chunks(x, gap=0.3, min_len=0.01)
    ch = [c for c in ch if db(x[c[0]:c[1]]) > -70]
    if len(ch) != len(DELAYS):
        print(f'{tag}: 音の塊が {len(ch)} 個 (期待 {len(DELAYS)})'); return None
    out = []
    for a, b in ch:
        y = np.abs(x[a:b]).max(1); pk = y.max()
        n = np.nonzero(y > pk * 0.01)[0][-1]
        mid = db(x[a + int(0.030 * SR):a + int(0.055 * SR)])
        out.append((n / SR * 1000, mid))
    return out
if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'both'
    os.makedirs(W, exist_ok=True); mid = os.path.join(W, 'b40.mid'); T = song(mid)
    res = {}
    if mode in ('emu', 'both'): res['エミュ'] = measure(render_emu(mid, os.path.join(W, 'b40_emu.npy'), ROMS153), 'エミュ')
    if mode in ('hw', 'both'): res['実機'] = measure(render_hw(mid, os.path.join(W, 'b40_hw.npy'), T + 4), '実機')
    for k, v in res.items():
        if not v: continue
        print(f'== {k} (PC {PC})')
        for i, (d, (ln, mid_db)) in enumerate(zip(DELAYS, v)):
            print(f'  {i+1} リセットの {d*1000:4.0f} ms 後   長さ {ln:6.1f} ms   30〜55 ms の音量 {mid_db:6.1f} dBFS (基準との差 {mid_db - v[0][1]:+5.1f} dB)')
