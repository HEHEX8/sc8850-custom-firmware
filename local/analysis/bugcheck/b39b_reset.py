#!/usr/bin/env python3
"""#39 を調べる途中で見つけたこと: XG の Part Mode (08 nn 07) を DRUM / DRUMS1 / DRUMS2 にすると、付け替え先のドラム・セットアップの
中身 (3n rr xx の編集) が初期値に戻る。同じセットアップを使う A10 の編集も消える (エミュ、2026-12-16)。
XG On → ポート A の Drum Setup 1 でスネア (鍵 38) の Pitch Coarse を +12 → (1 回目: 何もしない / 2 回目: B01 を DRUM に / 3 回目: A02 を DRUMS3 に) → A10 の鍵 38。
各回を XG On ごと 3 つ並べ、1 回目 (+12 のまま) と比べる。
    local/venv/bin/python local/analysis/bugcheck/b39b_reset.py [emu|hw|both]"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from b39_partmode import xg
CASES = [('Part Mode を送らない', None), ('B01 を DRUM に', (0x10, 1)), ('A02 を DRUMS3 に', (0x01, 4))]
PERIOD = 2.0
def song(path):
    A = Track(port=0); t = 0.2
    for name, pm in CASES:
        A.at(t, xg(0, 0, 0x7e, 0)); t += 0.4
        A.at(t, xg(2, 1, 0x0c, 0)); A.at(t, xg(2, 1, 0x2c, 0)); t += 0.1
        A.at(t, xg(0x30, 38, 0, 0x4c)); t += 0.1
        if pm: A.at(t, xg(8, pm[0], 7, pm[1]))
        t += 0.4
        A.at(t, [0x99, 38, 110]); A.at(t + 0.5, [0x89, 38, 0]); t += 1.0
    write_smf(path, [A]); return t + 0.5
def measure(x, tag):
    on = [a for a, b in chunks(x, min_len=0.0) if db(x[a:b]) > -70]
    if len(on) != len(CASES):
        print(f'{tag}: 音が {len(on)} 個'); return None
    segs = [x[a:a + 4000] for a in on]
    def wd(p, q): return 20 * np.log10(np.sqrt(((p - q) ** 2).mean()) / np.sqrt((q ** 2).mean()) + 1e-12)
    return [(wd(s, segs[0]), f0(s, 100, 4000)) for s in segs]
if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'both'
    os.makedirs(W, exist_ok=True); mid = os.path.join(W, 'b39b.mid'); T = song(mid)
    res = {}
    if mode in ('emu', 'both'): res['エミュ'] = measure(render_emu(mid, os.path.join(W, 'b39b_emu.npy'), ROMS153), 'エミュ')
    if mode in ('hw', 'both'): res['実機'] = measure(render_hw(mid, os.path.join(W, 'b39b_hw.npy'), T + 4), '実機')
    for k, r in res.items():
        print(f'== {k}: A10 の鍵 38 (+12 にしたあと)')
        if not r: continue
        for (name, _), (a, f) in zip(CASES, r):
            print(f'  {name:20s} 1 回目 (+12 のまま) との差 {a:6.1f} dB   一番強い成分 {f:7.1f} Hz')
