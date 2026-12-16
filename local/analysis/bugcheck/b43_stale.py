#!/usr/bin/env python3
"""#43 の修正 (Build 0156) の控えが古くならないか: XG On → ch2 を DRUMS2 → 31 26 00 = +12 → (XG On / GS リセット → XG On) → ch2 を DRUMS2 → ch2 の鍵 38。
リセットのあとは初期値に戻るのが正しい (純正・MU1000 とも)。0155 と同じ音なら控えは古くなっていない (2026-12-16)。
    BUGCHECK_ROMS=... local/venv/bin/python local/analysis/bugcheck/b43_stale.py"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
XGON = bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7'); GSR = bytes.fromhex('f0 41 10 42 12 40 00 7f 00 41 f7')
def xg(a, v): return bytes([0xf0, 0x43, 0x10, 0x4c, *a, v, 0xf7])
CASES = [('リセットなし (+12 のまま)', []), ('XG On', [XGON]), ('GS リセット → XG On', [GSR, XGON])]
T = Track(port=0); t = 0.3
for name, rs in CASES:
    T.at(t, XGON); T.at(t + 0.3, xg((0x08, 0x01, 0x07), 3)); T.at(t + 0.4, xg((0x31, 0x26, 0x00), 0x4c))
    for j, m in enumerate(rs): T.at(t + 0.6 + 0.3 * j, m)
    T.at(t + 1.3, xg((0x08, 0x01, 0x07), 3)); T.at(t + 1.4, [0xb1, 91, 0]); T.at(t + 1.41, [0xb1, 93, 0])
    T.at(t + 1.6, [0x91, 38, 100]); T.at(t + 1.8, [0x81, 38, 0]); t += 2.5
mid = os.path.join(W, 'b43_stale.mid'); write_smf(mid, [T])
x = render_emu(mid, os.path.join(W, 'b43_stale.npy'), ROMS153).astype(float).reshape(-1, 2)
for k, (name, _) in enumerate(CASES):
    a = int((0.3 + 2.5 * k + 1.55) * SR); seg = x[a:a + int(0.5 * SR)]
    print(f'  {name:24s} 一番強い成分 {f0(seg, 80, 2000):7.1f} Hz  {db(seg):6.1f} dBFS')
