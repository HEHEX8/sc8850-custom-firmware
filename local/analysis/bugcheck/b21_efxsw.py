#!/usr/bin/env python3
"""不具合候補 #21: EFX のスイッチ類に 2 以上を送ると、Off からなら音は Off のまま (1 だけがオン)、On からなら On のまま、を実機で確かめる (2026-12-16)。
Overdrive (40 03 00 = 01 10) の Amp Sw (40 03 05) に 0 → 1 → 0 → 64 → 1 → 64 と送り、毎回 A01 (EFX をかけたオルガン、PC 16) の C4 を鳴らす。
各回を 1 回目 (Off) と 2 回目 (On) の音と比べる (波形の差と、帯域ごとの音量の差)。最後に、40 03 05 を RQ1 で読んだ値を出す (実機のみ、本体 USB)。
    local/venv/bin/python local/analysis/bugcheck/b21_efxsw.py [emu|hw|both]"""
import os, subprocess, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
VALUES = [0, 1, 0, 64, 1, 64]
PERIOD = 1.9       # 1 回ぶんの長さ (送る 0.3 + 鳴らす 0.8 + 間 0.8)
EXPECT = ['Off', 'On', 'Off', 'On', 'On', 'On']   # Build 0154 から: 2 択の値は 0 / それ以外 = 1 に丸める (パネルの表示と同じ)。0153 までは 4 回目が Off (不具合)
if os.environ.get('B21_STOCK'): EXPECT[3] = 'Off'   # 0153 以前の像を確かめるとき
def song(path):
    tr = Track(); t = 0.2
    tr.at(t, GSRESET); t += 0.3
    for m in DRY + [gs([0x40, 3, 0], [0x01, 0x10]), gs([0x40, 0x41, 0x22], [1])]: tr.at(t, m)
    tr.at(t, [0xc0, 16]); t += 0.5
    for v in VALUES:
        tr.at(t, gs([0x40, 3, 5], [v])); t += 0.3
        tr.at(t, [0x90, 60, 100]); t += 0.8
        tr.at(t, [0x80, 60, 0]); t += 0.8
    write_smf(path, [tr]); return t + 0.5
def bands(x):
    y = x.mean(1); s = np.abs(np.fft.rfft(y * np.hanning(len(y)))) ** 2; fr = np.fft.rfftfreq(len(y), 1 / SR)
    edges = [100, 300, 1000, 3000, 10000]
    return np.array([10 * np.log10(s[(fr >= a) & (fr < b)].sum() + 1e-30) for a, b in zip(edges, edges[1:])])
def measure(x, tag):
    ch = chunks(x)   # 最初の塊の頭 = 1 回目の音の頭。あとは曲の間隔 (1.9 s) で切る (スイッチを送った瞬間の小さな音で区切りがずれるため)
    if not ch:
        print(f'{tag}: 音がない'); return None
    t0 = first_onset(x)
    segs = [x[t0 + int(i * PERIOD * SR) + 320:t0 + int(i * PERIOD * SR) + 320 + 24000] for i in range(len(VALUES))]
    def wd(p, q): return 20 * np.log10(np.sqrt(((p - q) ** 2).mean()) / np.sqrt((q ** 2).mean()) + 1e-12)
    out = []
    for s in segs:
        out.append((wd(s, segs[0]), wd(s, segs[1]), np.abs(bands(s) - bands(segs[0])).max(), np.abs(bands(s) - bands(segs[1])).max(), db(s)))
    return out
def rq1():
    sys.path.insert(0, os.path.join(ROOT, 'tools')); sys.path.insert(0, os.path.join(ROOT, 'tools', 'firmware'))
    import toolpath  # noqa: F401
    import sc8850_usbflash_send as H
    body = bytes([0x40, 3, 5, 0, 0, 1]); msg = bytes([0xf0, 0x41, 0x10, 0x42, 0x11]) + body + bytes([(-sum(body)) & 0x7f, 0xf7])
    p = subprocess.run([H.SYSEXIO, H.PORT, msg.hex(' '), 'listen:0.5'], capture_output=True, text=True)
    return [l for l in p.stdout.splitlines() if ' IN ' in l]
if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'both'
    os.makedirs(W, exist_ok=True); mid = os.path.join(W, 'b21.mid'); T = song(mid)
    res = {}
    if mode in ('emu', 'both'): res['エミュ'] = measure(render_emu(mid, os.path.join(W, 'b21_emu.npy'), ROMS153), 'エミュ')
    if mode in ('hw', 'both'): res['実機'] = measure(render_hw(mid, os.path.join(W, 'b21_hw.npy'), T + 4), '実機')
    for k, r in res.items():
        print(f'== {k} (波形の差 dB / 帯域の音量の最大の差 dB)')
        if not r: continue
        for i, (v, e) in enumerate(zip(VALUES, EXPECT)):
            a, b, c, d, lv = r[i]
            print(f'{i+1} Amp Sw = {v:3d} 見込み {e:3s}   1 回目 (Off) と {a:6.1f} / {c:4.1f}   2 回目 (On) と {b:6.1f} / {d:4.1f}   音量 {lv:6.1f} dBFS')
    if mode in ('hw', 'both'):
        print('RQ1 40 03 05 の返事:', rq1())
