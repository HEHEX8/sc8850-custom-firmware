#!/usr/bin/env python3
"""不具合候補 #39: XG の Part Mode (08 nn 07) のドラム・セットアップがポートを見ない、を実機で確かめる (2026-12-16)。
セットアップは 8 組 (番号 = ポート × 2 + Drum1 / Drum2)。エミュの記録: どのポートのパートでも DRUM / DRUMS1 = 0 (A の Drum1)、DRUMS3 = 2 (B の Drum1)。
XG On → B01 (nn 0x10) を DRUM、A02 (nn 01) を DRUMS3 に → ポート A の Drum Setup 1 (30 26 00) でスネア (鍵 38) の Pitch Coarse を +12 →
(順が大事: Part Mode を DRUM / DRUMS1 / DRUMS2 にすると、付け替え先のセットアップの中身が初期値に戻る (エミュ、2026-12-16)) →
鍵 38 を A10・B10・B01・A02 の順に鳴らし、A10 (+12 のスネア) と B10 (元のスネア) のどちらと同じ音かを波形の差で見る。
    local/venv/bin/python local/analysis/bugcheck/b39_partmode.py [emu|hw|both]"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
def xg(a, b, c, *data):
    return bytes([0xf0, 0x43, 0x10, 0x4c, a, b, c] + list(data) + [0xf7])
PLAYS = [('A10 (ポート A のドラム)', 0, 9), ('B10 (ポート B のドラム)', 1, 9), ('B01 (Part Mode = DRUM)', 1, 0), ('A02 (Part Mode = DRUMS3)', 0, 1)]
PERIOD = 1.5
def song(path):
    A, B = Track(port=0), Track(port=1); t = 0.2
    A.at(t, xg(0, 0, 0x7e, 0)); t += 0.4
    for m in [xg(2, 1, 0x0c, 0), xg(2, 1, 0x2c, 0), xg(2, 1, 0x56, 0x40, 0)]: A.at(t, m)   # リバーブ・コーラスの戻りを 0、Variation を Thru
    t += 0.1
    A.at(t, xg(8, 0x10, 7, 1)); t += 0.1                  # B01 = DRUM
    A.at(t, xg(8, 0x01, 7, 4)); t += 0.1                  # A02 = DRUMS3
    A.at(t, xg(0x30, 38, 0x00, 0x4c)); t += 0.4           # Drum Setup 1、鍵 38 の Pitch Coarse +12 (Part Mode の後に。DRUM にするとセットアップ 0 が初期値に戻るため)
    for name, port, ch in PLAYS:
        tr = A if port == 0 else B
        tr.at(t, [0x90 | ch, 38, 110]); tr.at(t + 0.5, [0x80 | ch, 38, 0]); t += PERIOD
    write_smf(path, [A, B]); return t + 0.5
def measure(x, tag):
    ch = chunks(x)
    if not ch:
        print(f'{tag}: 音がない'); return None
    t0 = first_onset(x)
    segs = [x[t0 + int(i * PERIOD * SR):t0 + int(i * PERIOD * SR) + 16000] for i in range(len(PLAYS))]
    def wd(p, q): return 20 * np.log10(np.sqrt(((p - q) ** 2).mean()) / np.sqrt((q ** 2).mean()) + 1e-12)
    return [(wd(s, segs[0]), wd(s, segs[1]), db(s), f0(s, 100, 4000)) for s in segs]
if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'both'
    os.makedirs(W, exist_ok=True); mid = os.path.join(W, 'b39.mid'); T = song(mid)
    res = {}
    if mode in ('emu', 'both'): res['エミュ'] = measure(render_emu(mid, os.path.join(W, 'b39_emu.npy'), ROMS153), 'エミュ')
    if mode in ('hw', 'both'): res['実機'] = measure(render_hw(mid, os.path.join(W, 'b39_hw.npy'), T + 4), '実機')
    for k, r in res.items():
        print(f'== {k} (波形の差 dB)')
        if not r: continue
        for (name, _, _), (a, b, lv, f) in zip(PLAYS, r):
            print(f'{name:26s} A10 (+12) と {a:6.1f}   B10 (元) と {b:6.1f}   音量 {lv:6.1f} dBFS   一番強い成分 {f:7.1f} Hz')
