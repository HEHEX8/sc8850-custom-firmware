#!/usr/bin/env python3
"""#44 / #45 を実機で確かめる (2026-12-16、Build 0155)。b45_setup.py / b44_ram.py と同じ試しを 1 本の SMF にして録る。
#45: XG On のあと、ドラムのパート (A10 = セットアップ 0、A01 に CC0 = 127 = 1、B10 = 2、C10 = 4) の鍵 38 を鳴らし、3n rr 01 (鍵 38 の Pitch Fine) = 7F を
     送ってもう一度鳴らす。n = 0〜4。直っていれば、セットアップの番号 = n のときだけ変わる。
#44: ポート C の ch1 に CC0 = 127 (セットアップ 5) の鍵 32 / 33 / 34 を鳴らし、XG の文字表示とポート A のドラムの NRPN を送ってもう一度鳴らす。変わらなければ直っている。
    local/venv/bin/python local/analysis/bugcheck/b4445_hw.py [emu|hw]"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
XGON = bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7')
TEXT = bytes.fromhex('f0 43 10 4c 06 00 00') + b'HELLO SC-8850' + b'\xf7'
PARTS = [('A10 (0)', 0, 9, False), ('A01 Drum2 (1)', 0, 0, True), ('B10 (2)', 1, 9, False), ('C10 (4)', 2, 9, False)]
def cases():
    out = []
    for name, port, ch, d2 in PARTS:
        for n in range(5):
            out.append(('45', name, port, ch, d2, 38, [bytes([0xf0, 0x43, 0x10, 0x4c, 0x30 | n, 38, 1, 0x7f, 0xf7])], n))
    for key in (32, 33, 34):
        out.append(('44', 'C01 Drum2 (5)', 2, 0, True, key, [TEXT, bytes.fromhex('b9 63 14'), bytes.fromhex('b9 62 24'), bytes.fromhex('b9 06 20')], None))
    return out
STEP = 2.0
def song(path):
    tr = [Track(port=p) for p in range(4)]; t = 0.3
    for kind, name, port, ch, d2, key, msgs, n in cases():
        tr[0].at(t, XGON); t += 0.3
        T = tr[port]
        if d2:
            T.at(t, [0xb0 | ch, 0, 127]); T.at(t, [0xb0 | ch, 32, 0]); T.at(t, [0xc0 | ch, 0])
        T.at(t, [0xb0 | ch, 91, 0]); T.at(t, [0xb0 | ch, 93, 0]); t += 0.2
        T.at(t, [0x90 | ch, key, 100]); T.at(t + 0.3, [0x80 | ch, key, 0]); t += 0.6
        for m in msgs: tr[0].at(t, m)
        t += 0.3
        T.at(t, [0x90 | ch, key, 100]); T.at(t + 0.3, [0x80 | ch, key, 0]); t += 0.6
    write_smf(path, tr); return t + 0.5
def head(x, t):
    """予定の時刻 t の 0.05 s 前から 0.25 s 後までで、最初に −50 dBFS を超える標本 (打点の頭)"""
    lo = max(t - int(0.05 * SR), 0); seg = np.abs(x[lo:t + int(0.25 * SR)]).max(1)
    k = np.nonzero(seg > 10 ** (-50 / 20))[0]
    return lo + (int(k[0]) if len(k) else int(0.05 * SR))
def report(x, tag):
    """打点は曲の時刻表どおり (1 回 2.0 s、打点は頭から 0.5 s と 1.4 s)。最初の音の頭 (−70 dBFS を超える塊) を 0.8 s に合わせて切る"""
    cs = cases(); a0 = first_onset(x)
    if a0 is None: print(f'{tag}: 音がない'); return
    off = a0 - int(0.8 * SR)
    print(f'== {tag}: 前後の差 (dB、低いほど同じ音)')
    res = {}
    for i, c in enumerate(cs):
        t0 = head(x, off + int((0.3 + STEP * i + 0.5) * SR)); t1 = head(x, off + int((0.3 + STEP * i + 1.4) * SR))
        p, q = x[t0:t0 + 6000], x[t1:t1 + 6000]
        res[i] = 20 * np.log10(np.sqrt(((p - q) ** 2).mean()) / (np.sqrt((p ** 2).mean()) + 1e-20) + 1e-12)
    print('  #45            ' + '  '.join(f'3{n} rr 01' for n in range(5)))
    for j, (name, *_ ) in enumerate(PARTS):
        print(f'  {name:14s} ' + '  '.join(f'{res[j * 5 + n]:8.1f}' for n in range(5)))
    for i, c in enumerate(cs):
        if c[0] == '44': print(f'  #44 {c[1]} の鍵 {c[5]}: 文字表示と NRPN の前後 {res[i]:.1f} dB')
if __name__ == '__main__':
    mode = sys.argv[1] if len(sys.argv) > 1 else 'hw'
    os.makedirs(W, exist_ok=True); mid = os.path.join(W, 'b4445.mid'); T = song(mid)
    if mode == 'emu': report(render_emu(mid, os.path.join(W, 'b4445_emu.npy'), ROMS153), 'エミュ')
    else: report(render_hw(mid, os.path.join(W, 'b4445_hw.npy'), T + 3), '実機')
