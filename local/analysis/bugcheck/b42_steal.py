#!/usr/bin/env python3
"""不具合候補 #42: ボイスの奪い取り (0x7258) が、割り当てたばかりで鳴っていない音を止める、を実機で確かめる (2026-12-16)。
同じ瞬間に、63 パート (Piano 1 = 2 ボイス) が 2 音ずつ (252 ボイスぶん) と、1 パート (Ocarina = 1 ボイス) が C7 (2093 Hz) を鳴らす。
割り当ては A01 → D16 の順。エミュの記録では、塊の後ろのほう (D02〜D14) の音は、後の音の割り当てに奪われて鳴らないまま消える。
D16 は最後に割り当てるので奪われない (2026-12-16 のエミュで確認)。
Build 0154 の修正後の見込み: 先に割り当てた A・B の音 (128 ボイスぶん) が鳴り、C・D の音は、優先度の高いパートの音を奪えずに捨てられる (高い音は B08 だけ鳴る)。
最後の対照「A01 が塊の最後に届く」は、優先度の低いパートのキー・オン待ちの音を奪って鳴る (純正・修正後とも)。高い音を鳴らすパートを D02 / D08 / D14 / D16 / C08 と変え、
2093 Hz ± 25 Hz の帯域の音量を、高い音なしの曲と比べる。小さな塊 (12 パート = 46 ボイス) の D08 を対照に。
    local/venv/bin/python local/analysis/bugcheck/b42_steal.py [emu|hw|both]"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
ALL = [(p, c) for p in range(4) for c in range(16)]
TONES = [(1, 7), (2, 1), (2, 7), (2, 13), (3, 1), (3, 7), (3, 13), (3, 15)]   # 高い音を鳴らすパート: B08 / C02 / C08 / C14 / D02 / D08 / D14 / D16
NAMES = {(p, c): 'ABCD'[p] + f'{c + 1:02d}' for p, c in ALL}
T_ON = 1.5
def song(path, tone, nparts=64, last=False):
    """tone のパートだけ Ocarina の C7、ほかの nparts - 1 パート (A01 から順) は Piano 1 の 2 音。tone = None なら高い音なし"""
    tr = [Track(port=p) for p in range(4)]
    tr[0].at(0.2, GSRESET)
    for m in DRY: tr[0].at(0.6, m)
    others = [pc for pc in ALL if pc != tone][:nparts - 1]
    for p, c in others:
        tr[p].at(0.8, [0xc0 | c, 0])
        for k in (36, 43):
            tr[p].at(T_ON, [0x90 | c, k, 100]); tr[p].at(T_ON + 1.0, [0x80 | c, k, 0])
    if tone:
        p, c = tone
        t = tr[p]
        if last:                            # 同じ時刻のほかの音より後に届くよう、最後のトラックに置く (塊の最後に割り当てられる)
            t = Track(port=p); tr.append(t)
        t.at(0.8, [0xc0 | c, 79]); t.at(T_ON, [0x90 | c, 96, 110]); t.at(T_ON + 1.0, [0x80 | c, 96, 0])
    write_smf(path, tr); return T_ON + 2.0
def band(x, f=2093.0, w=25):
    y = x.mean(1) * np.hanning(len(x)); s = np.abs(np.fft.rfft(y)) ** 2; fr = np.fft.rfftfreq(len(y), 1 / SR)
    return 10 * np.log10(s[(fr > f - w) & (fr < f + w)].sum() + 1e-30)
def measure(x):
    a = first_onset(x)
    if a is None: return None
    return band(x[a + int(0.1 * SR):a + int(0.6 * SR)]), db(x[a:a + int(0.6 * SR)])
if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'both'
    os.makedirs(W, exist_ok=True)
    cases = [('高い音なし (63 パート)', None, 64)] + [(f'{NAMES[t]} が高い音 (64 パート)', t, 64) for t in TONES] + [('D08 が高い音、小さな塊 (12 パート)', (3, 7), 12, False),
             ('A01 が高い音、塊の最後に届く (64 パート)', (0, 0), 64, True)]
    cases = [c if len(c) == 4 else c + (False,) for c in cases]
    for where in (['emu'] if mode == 'emu' else ['hw'] if mode == 'hw' else ['emu', 'hw']):
        print(f'== {"エミュ" if where == "emu" else "実機"} (2093 Hz ± 25 Hz の帯域、0.1〜0.6 s)')
        base = None
        for k, (name, tone, n, last) in enumerate(cases):
            mid = os.path.join(W, f'b42_{k}.mid'); T = song(mid, tone, n, last)
            x = render_emu(mid, os.path.join(W, f'b42_{k}_emu.npy'), ROMS153) if where == 'emu' else render_hw(mid, os.path.join(W, f'b42_{k}_hw.npy'), T + 4)
            r = measure(x)
            if r is None: print(f'  {name}: 音がない'); continue
            if base is None: base = r[0]
            print(f'  {name:32s} 帯域 {r[0]:6.1f} dB (高い音なしとの差 {r[0] - base:+6.1f})   全体 {r[1]:6.1f} dBFS')
