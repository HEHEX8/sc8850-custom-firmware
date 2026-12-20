#!/usr/bin/env python3
"""バグ候補 #19 (Stereo-EQ M1 の周波数の係数が切り捨てられ、315 Hz が 279 Hz 近くに来る) の実機の試験:
純音 (2600 Sine、PC 81 MSB 8) を 180 から 720 Hz まで 4 分の 1 半音の刻み (音符 + ピッチベンド) で、
挿入の Stereo-EQ に通して掃引する SMF を 4 回:
平ら (どの利得も 0 dB)、次に M1 を 315 Hz、400 Hz、630 Hz、それぞれ Q 9 / +12 dB で。その録音の
測り (それぞれの刻みの大きさを平らの回と比べる -> 山)。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_peqfreq.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_peqfreq.py measure REC.wav [REC2.wav ...]

ROM の係数 (floor(128 * 2 sin(pi f / 32000))) からの見込み: 山は 279 / 398 / 597 Hz の近く。
ファームが四捨五入していたら: 319 / 398 / 624 Hz。400 Hz は対照 (そのバイトはちょうど)。
どの刻みも STEP 秒続く。測りは、最初の立ち上がりの後の掃引の時刻から回を見つける。
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_efx_tables import gs  # noqa: E402
from sc8850_hwtest_revtime import load_wav  # noqa: E402

F_LO, F_HI, STEPS_PER_SEMI = 180.0, 720.0, 4
STEP, NOTE_ON = 0.35, 0.30
PASSES = (('flat', None), ('315 Hz', 2), ('400 Hz', 3), ('630 Hz', 5))   # M1 Freq のパネルの段 (SysEx の値 = 段 x 8 + 4)
EXPECT = {'315 Hz': (279, 319), '400 Hz': (398, 398), '630 Hz': (597, 624)}
SETUP, GAP = 3.0, 2.0


def sx(line):
    return bytes.fromhex(line[5:])


def steps():
    n = int(round(12 * STEPS_PER_SEMI * np.log2(F_HI / F_LO)))
    return [F_LO * 2 ** (k / (12 * STEPS_PER_SEMI)) for k in range(n + 1)]


def note_bend(f):
    m = 69 + 12 * np.log2(f / 440)
    key = int(round(m))
    bend = int(round(8192 + 8192 * (m - key) / 2))       # ベンドの幅 +-2 半音 (GS の既定)
    return key, max(0, min(16383, bend))


def pass_len():
    return len(steps()) * STEP


def events():
    ev = [(0.0, GS_RESET)]
    t = 0.5
    def at(msg):
        nonlocal t
        ev.append((t, msg))
        t += 0.04
    for m in ('b0 00 08', 'b0 20 04', 'c0 50', 'b0 5b 00', 'b0 5d 00', 'b0 5e 00', 'b0 01 00', 'b0 07 64', 'b0 0b 7f'):
        at(bytes.fromhex(m))
    at(sx(gs(0x400300, [0x01, 0x00])))                    # EFX の種類 Stereo-EQ
    t += 0.3
    for p, v in ((1, 64), (3, 64), (5, 4), (6, 64), (9, 64), (10, 127)):   # 利得 0 dB、M1 Q 9、レベル 127
        at(sx(gs(0x400303 + p, [v])))
    for a in (0x400317, 0x400318, 0x400319):              # EFX からリバーブ / コーラス / ディレイへの送りを切る
        at(sx(gs(a, [0])))
    at(sx(gs(0x404122, [1])))                             # パート 1 を EFX に通す
    start = SETUP
    for k, (name, step) in enumerate(PASSES):
        p0 = start + k * (pass_len() + GAP)
        if step is not None:
            ev.append((p0 - 1.2, sx(gs(0x400303 + 4, [step * 8 + 4]))))
            ev.append((p0 - 0.8, sx(gs(0x400303 + 6, [76]))))
        for j, f in enumerate(steps()):
            key, bend = note_bend(f)
            s = p0 + j * STEP
            ev.append((s - 0.02, bytes([0xe0, bend & 0x7f, bend >> 7])))
            ev.append((s, bytes([0x90, key, 100])))
            ev.append((s + NOTE_ON, bytes([0x80, key, 0])))
    return ev


def measure(path):
    a, sr = load_wav(path)
    x = a.mean(axis=1)
    env = np.abs(x)
    thr = env.max() * 0.05
    first = int(np.argmax(env > thr))               # 平らの回の最初の刻みの立ち上がり
    fs = steps()
    lv = {}
    for k, (name, _) in enumerate(PASSES):
        row = []
        for j in range(len(fs)):
            s = first + int(((k * (pass_len() + GAP)) + j * STEP + 0.08) * sr)
            seg = x[s:s + int(0.18 * sr)]
            row.append(20 * np.log10(np.sqrt(np.mean(seg ** 2)) + 1e-12))
        lv[name] = np.array(row)
    lf = np.log2(fs)
    print(path.split('/')[-1])
    for name, _ in PASSES[1:]:
        d = lv[name] - lv['flat']
        i = int(np.argmax(d))
        if 0 < i < len(d) - 1:                     # 上の 3 点を通る放物線 (周波数は対数)
            y0, y1, y2 = d[i - 1], d[i], d[i + 1]
            off = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2)
            fpk = 2 ** (lf[i] + off * (lf[1] - lf[0]))
        else:
            fpk = fs[i]
        lo, hi = EXPECT[name]
        print(f'  M1 {name:>7s}: 山 {fpk:6.1f} Hz、+{d[i]:5.2f} dB   (ROM の切り捨てなら {lo} Hz、四捨五入なら {hi} Hz)')


def main():
    if sys.argv[1] == 'make':
        out = sys.argv[2]
        os.makedirs(out, exist_ok=True)
        open(os.path.join(out, 'SC8850_PEQ_FREQ.mid'), 'wb').write(smf(events(), 'Stereo-EQ M1 frequency check'))
        print(f'{len(steps())} 刻み x {len(PASSES)} 回、{SETUP + len(PASSES) * (pass_len() + GAP):.0f} 秒')
    else:
        for p in sys.argv[2:]:
            measure(p)


if __name__ == '__main__':
    main()
