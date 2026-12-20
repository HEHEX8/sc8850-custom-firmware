#!/usr/bin/env python3
"""バグ候補 #20 (GS の Delay の時間を変えると、Chorus の Feedback の係数が黙って 0 になる) の実機の試験。システムの
Chorus を固定の櫛形フィルター (comb) にし (Rate 0、Depth 0、Delay 127、Feedback 127、Level 127、先への送りなし)、
3 つの段それぞれで木魚 (woodblock) を 3 回入れる SMF: 設定したまま、Delay Time Center を変えた後 (40 01 52)、
Chorus Feedback を 126 の次に 127 と送った後 (40 01 3B。127 だけ送っても効かない、ファームは変わらない値を飛ばす)。
それを録音したものの測り方も付ける。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_chofb.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_chofb.py measure REC.wav [REC2.wav ...]

ファームから見込む結果 (ディレイの設定し直し 0x25c764 が XP チップ 0 の CRAM 0x97 に 0 を書き、戻す手順は書き直さない):
段 1 と 3 はコーラスのこだまが続いて鳴り、段 2 は元の打音と 1 回のこだまだけ。測り方は、打ごとに、最初のこだまの後の
エネルギーを打音に対する比で出す。
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_efx_tables import gs  # noqa: E402
from sc8850_hwtest_revtime import load_wav  # noqa: E402

HITS, GAP, START = 3, 2.0, 3.0
PHASES = ('設定したまま', 'Delay Time を変えた後', 'Chorus Feedback 126 -> 127 の後')


def sx(line):
    return bytes.fromhex(line[5:])


def hit_times():
    out = []
    for p in range(len(PHASES)):
        base = START + p * (HITS * GAP + 2.0)
        out += [base + k * GAP for k in range(HITS)]
    return out


def events():
    ev = [(0.0, GS_RESET)]
    t = 0.5

    def at(msg):
        nonlocal t
        ev.append((t, msg))
        t += 0.05
    for m in ('b0 00 00', 'b0 20 00', 'c0 73', 'b0 5b 00', 'b0 5d 7f', 'b0 5e 00', 'b0 07 64'):
        at(bytes.fromhex(m))
    # Chorus: Pre-LPF 0、Level 127、Feedback 127、Delay 127、Rate 0、Depth 0、Reverb へ 0、Delay へ 0
    for a, v in ((0x400139, 0), (0x40013a, 127), (0x40013b, 127), (0x40013c, 127), (0x40013d, 0), (0x40013e, 0),
                 (0x40013f, 0), (0x400140, 0)):
        at(sx(gs(a, [v])))
    times = hit_times()
    p2 = START + 1 * (HITS * GAP + 2.0)
    p3 = START + 2 * (HITS * GAP + 2.0)
    ev.append((p2 - 1.5, sx(gs(0x400152, [40]))))           # Delay Time Center 97 -> 40 (ディレイへは何も送らない)
    ev.append((p3 - 1.6, sx(gs(0x40013b, [126]))))          # Chorus Feedback をもう一度: 同じ値は無視される (変化なし) ので、
    ev.append((p3 - 1.5, sx(gs(0x40013b, [127]))))          # 126 を挟んでファームに書き直させる
    for s in times:
        ev += [(s, bytes.fromhex('90 4c 7f')), (s + 0.05, bytes.fromhex('80 4c 00'))]
    return ev


def measure(path):
    a, sr = load_wav(path)
    x = a.mean(axis=1)
    env = np.abs(x)
    first = int(np.argmax(env > env.max() * 0.2))
    t0 = hit_times()[0]
    print(path.split('/')[-1])
    for k, s in enumerate(hit_times()):
        i = first + int((s - t0) * sr)
        seg = x[i:i + int(1.5 * sr)]
        hitE = np.sum(seg[:int(0.03 * sr)] ** 2)
        tail = np.sum(seg[int(0.10 * sr):] ** 2)              # 元の打音と最初のこだまの後 (コーラスの遅れ ~ 40 ms)
        print(f'  {PHASES[k // HITS]:30s} 打 {k % HITS + 1}: 余韻 / 打音 {10 * np.log10(tail / hitE + 1e-12):6.1f} dB')


def main():
    if sys.argv[1] == 'make':
        out = sys.argv[2]
        os.makedirs(out, exist_ok=True)
        open(os.path.join(out, 'SC8850_CHORUS_FB.mid'), 'wb').write(smf(events(), 'Chorus Feedback vs Delay Time'))
        print(f'{hit_times()[-1] + 3:.0f} s')
    else:
        for p in sys.argv[2:]:
            measure(p)


if __name__ == '__main__':
    main()
