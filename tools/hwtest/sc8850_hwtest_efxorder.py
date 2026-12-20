#!/usr/bin/env python3
"""バグ候補 #22、#24、#25 (DSP の状態が送る順番に依存する挿入 EFX のパラメーター。tools/bughunt/sc8850_efx_order_check.py
で見つけた) の実機の試験: SMF 1 つ、パート 1 を EFX に通し、3 つの区間:

  #22 Stereo Flanger: Depth 100 の後に Feedback 24 (Feedback が最後) で鋸波の音符、次に Depth 99 -> 100 を
      送り直した後に同じもの。見込み: 2 つ目の音符が約 3 dB 小さい (Feedback から作る係数は、
      ほかのパラメーターの処理だけが書く)。
  #25 FB P.Shifter: 種類を選んだ直後に鋸波の音符、次に Hi Gain 59 -> 58 (その既定値) の後。見込み:
      2 つ目の音符が約 2 dB 小さい (像の Hi Gain の棚の b1 は、Hi Gain を書くまで符号が逆)。
  (#23 Clean Gt Multi 1 は取り下げた: それが古いまま残す語は、コーラスのモードでは信号の道筋にない。lsp_sim は
      どちらの順でも同じインパルス応答を出す。)
  #24 Bass Multi、Cmp / OD / CF 切り、EQ M Gain -10 dB: 鋸波の音符、次に OD Amp 0 -> 1 の後、次に EQ M Gain 13 -> 14 の後。
      見込み: 真ん中の音符で 2 kHz の凹みが約 6 dB 浅く、最後の音符で戻る。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_efxorder.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_efxorder.py measure REC.wav [REC2.wav ...]

(#21 は録音が要らない: GTR Multi 1 で 40 03 06 = 0 の次に 64 を送り、コンプレッサーが切れたままなのにパネルが On と
言うのを見る。) 測りは最初の立ち上がりを見つけ、どの区間も SMF の時刻から取る。
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_efx_tables import gs  # noqa: E402
from sc8850_hwtest_revtime import load_wav  # noqa: E402

NOTE = 3.0          # 伸ばす音符
HIT_GAP = 1.5


def sx(line):
    return bytes.fromhex(line[5:])


def p(n, v):
    return sx(gs(0x400303 + n, [v]))


def plan():
    """[(時刻, バイト列)] の事象と、測る [(種類, 名札, 始め, 長さ)] の区間。"""
    ev, seg = [(0.0, GS_RESET)], []
    t = 0.5

    def at(msg, dt=0.05):
        nonlocal t
        ev.append((t, msg))
        t += dt

    def note(key, label, kind='rms', length=NOTE):
        nonlocal t
        t += 0.5
        ev.append((t, bytes([0x90, key, 100])))
        ev.append((t + length, bytes([0x80, key, 0])))
        seg.append((kind, label, t, length))
        t += length + 1.0

    def hits(label, n=3):
        nonlocal t
        t += 0.5
        for k in range(n):
            ev.append((t, bytes.fromhex('90 4c 7f')))
            ev.append((t + 0.05, bytes.fromhex('80 4c 00')))
            seg.append(('tail', f'{label} 打撃 {k + 1}', t, HIT_GAP - 0.1))
            t += HIT_GAP
        t += 0.5
    for m in ('b0 5b 00', 'b0 5d 00', 'b0 5e 00', 'b0 07 64', 'b0 0b 7f'):
        at(bytes.fromhex(m))
    at(sx(gs(0x404122, [1])))                                # パート 1 を EFX に通す
    # 22: Stereo Flanger
    at(bytes.fromhex('c0 51'))                               # Saw Wave
    at(sx(gs(0x400300, [0x01, 0x23])), 0.5)
    at(p(4, 100))
    at(p(5, 24))
    note(0x30, '#22 Feedback を最後に送った')
    at(p(4, 99))
    at(p(4, 100))
    note(0x30, '#22 Depth を送り直した後')
    # 24: Bass Multi
    at(bytes.fromhex('c0 51'))
    at(sx(gs(0x400300, [0x04, 0x05])), 0.5)
    for n, v in ((3, 0), (8, 0), (18, 0), (6, 0), (12, 14)):
        at(p(n, v))
    note(0x30, '#24 EQ M Gain -10 dB', 'band')
    at(p(6, 1))
    note(0x30, '#24 OD Amp を送った後', 'band')
    at(p(12, 13))
    at(p(12, 14))
    note(0x30, '#24 EQ M Gain を送り直した後', 'band')
    # 25: 選んだ直後の FB P.Shifter、次に Hi Gain 59 -> 58 (その既定値) の後。これで係数が書かれる
    at(sx(gs(0x400300, [0x01, 0x61])), 0.5)
    note(0x30, '#25 選んだままの FB P.Shifter')
    at(p(17, 59))
    at(p(17, 58))
    note(0x30, '#25 Hi Gain 59 -> 58 の後')
    return ev, seg


def measure(path):
    a, sr = load_wav(path)
    x = a.mean(axis=1)
    _, seg = plan()
    env = np.abs(x)
    first = int(np.argmax(env > env.max() * 0.05))
    t0 = seg[0][2]
    print(path.split('/')[-1])
    for kind, label, start, length in seg:
        i = first + int((start - t0) * sr)
        s = x[i:i + int(length * sr)]
        if kind == 'rms':
            m = s[int(0.5 * sr):]
            print(f'  {label:32s} 大きさ {20 * np.log10(np.sqrt(np.mean(m ** 2)) + 1e-12):6.2f} dB')
        elif kind == 'tail':
            hit = np.sum(s[:int(0.03 * sr)] ** 2)
            tail = np.sum(s[int(0.10 * sr):] ** 2)
            print(f'  {label:32s} 尾 / 打撃 {10 * np.log10(tail / hit + 1e-12):6.1f} dB')
        else:
            m = s[int(0.5 * sr):]
            f = np.fft.rfftfreq(len(m), 1 / sr)
            P = np.abs(np.fft.rfft(m * np.hanning(len(m)))) ** 2
            band = lambda lo, hi: 10 * np.log10(P[(f >= lo) & (f < hi)].sum() + 1e-20)
            print(f'  {label:32s} 1.4-2.8 kHz から 140-280 Hz を引いたもの {band(1400, 2800) - band(140, 280):6.2f} dB')


def main():
    if sys.argv[1] == 'make':
        out = sys.argv[2]
        os.makedirs(out, exist_ok=True)
        ev, seg = plan()
        open(os.path.join(out, 'SC8850_EFX_ORDER.mid'), 'wb').write(smf(ev, 'EFX parameter order #22 #24 #25'))
        print(f'{seg[-1][2] + seg[-1][3] + 2:.0f} s')
    else:
        for path in sys.argv[2:]:
            measure(path)


if __name__ == '__main__':
    main()
