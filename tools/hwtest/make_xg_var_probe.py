#!/usr/bin/env python3
"""XG のヴァリエーションの種類を 1 つずつ確かめる SMF と、録音を測る道具 (2026-10-25)。

種類は MU2000 取扱説明書 2 の「VARIATION、INSERTION1〜4」の一覧 (98 種、NO EFFECT と THRU は変化なしの基準)。
XG System On のあと、1 種類 2.6 秒:
  t-0.10 種類を選ぶ (02 01 40)、INSERTION 接続 (02 01 5A = 00)、パート OFF (02 01 5B = 7F)
  t+0.10 A: CleanGtr のフレーズ (最後の音を伸ばして 0.75 秒で止める) → 余韻
  t+1.15 パート 1 に挿す (02 01 5B = 00)
  t+1.30 B: A と同じ → 余韻、t+2.40 パート OFF に戻す
曲は 3 本 (xgvar_1〜3)。

    local/venv/bin/python tools/hwtest/make_xg_var_probe.py [出力フォルダー]          (既定 local/hwtest/xg_probe)
    local/venv/bin/python tools/hwtest/make_xg_var_probe.py --measure 録音.wav ...    (名前の xgvar_<番号> で種類を引く)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import make_std_tests as M  # noqa: E402

STEP = 2.6
# (MSB, LSB, 名前)。51 番 AMP SIM.+ROTARY SP. は一覧で 46H 03H だが、LSB/MSB の表では 45H の LSB 03
TYPES = [(0x00, 0x00, 'NO EFFECT'), (0x01, 0x00, 'HALL1'), (0x01, 0x01, 'HALL2'), (0x01, 0x06, 'HALL M'), (0x01, 0x07, 'HALL L'),
         (0x02, 0x00, 'ROOM1'), (0x02, 0x01, 'ROOM2'), (0x02, 0x02, 'ROOM3'), (0x02, 0x05, 'ROOM S'), (0x02, 0x06, 'ROOM M'),
         (0x02, 0x07, 'ROOM L'), (0x03, 0x00, 'STAGE1'), (0x03, 0x01, 'STAGE2'), (0x04, 0x00, 'PLATE'), (0x04, 0x07, 'GM PLATE'),
         (0x05, 0x00, 'DELAY L,C,R'), (0x06, 0x00, 'DELAY L,R'), (0x07, 0x00, 'ECHO'), (0x08, 0x00, 'CROSS DELAY'), (0x09, 0x00, 'ER1'),
         (0x09, 0x01, 'ER2'), (0x0A, 0x00, 'GATE REVERB'), (0x0B, 0x00, 'REVERSE GATE'), (0x10, 0x00, 'WHITE ROOM'), (0x11, 0x00, 'TUNNEL'),
         (0x12, 0x00, 'CANYON'), (0x13, 0x00, 'BASEMENT'), (0x14, 0x00, 'KARAOKE 1'), (0x14, 0x01, 'KARAOKE 2'), (0x14, 0x02, 'KARAOKE 3'),
         (0x41, 0x00, 'CHORUS1'), (0x41, 0x01, 'CHORUS2'), (0x41, 0x02, 'CHORUS3'), (0x41, 0x08, 'CHORUS4'), (0x41, 0x03, 'GM CHORUS 1'),
         (0x41, 0x04, 'GM CHORUS 2'), (0x41, 0x05, 'GM CHORUS 3'), (0x41, 0x06, 'GM CHORUS 4'), (0x41, 0x07, 'FB CHORUS'), (0x42, 0x00, 'CELESTE1'),
         (0x42, 0x01, 'CELESTE2'), (0x42, 0x02, 'CELESTE3'), (0x42, 0x08, 'CELESTE4'), (0x43, 0x00, 'FLANGER 1'), (0x43, 0x01, 'FLANGER 2'),
         (0x43, 0x08, 'FLANGER 3'), (0x43, 0x07, 'GM FLANGER'), (0x44, 0x00, 'SYMPHONIC'), (0x45, 0x00, 'ROTARY SP.'), (0x45, 0x01, 'DIST+ROTARY SP.'),
         (0x45, 0x02, 'OVERDRIVE+ROTARY SP.'), (0x45, 0x03, 'AMP SIM.+ROTARY SP.'), (0x46, 0x00, 'TREMOLO'), (0x47, 0x00, 'AUTO PAN'), (0x48, 0x00, 'PHASER 1'),
         (0x48, 0x08, 'PHASER 2'), (0x49, 0x00, 'DISTORTION'), (0x49, 0x01, 'COMP+DISTORTION'), (0x49, 0x08, 'STEREO DISTORTION'), (0x4A, 0x00, 'OVER DRIVE'),
         (0x4A, 0x08, 'STEREO OVER DRIVE'), (0x4B, 0x00, 'AMP SIM.'), (0x4B, 0x08, 'STEREO AMP SIM.'), (0x4C, 0x00, '3BAND EQ'), (0x4D, 0x00, '2BAND EQ'),
         (0x4E, 0x00, 'AUTO WAH'), (0x4E, 0x01, 'AUTO WAH+DIST'), (0x4E, 0x02, 'AUTO WAH+OVERDRIVE'), (0x50, 0x00, 'PITCH CHANGE'), (0x50, 0x01, 'PITCH CHANGE2'),
         (0x51, 0x00, 'HARMONIC ENHANCER'), (0x52, 0x00, 'TOUCH WAH 1'), (0x52, 0x08, 'TOUCH WAH 2'), (0x52, 0x01, 'TOUCH WAH+DIST'), (0x52, 0x02, 'TOUCH WAH+OVERDRIVE'),
         (0x53, 0x00, 'COMPRESSOR'), (0x54, 0x00, 'NOISE GATE'), (0x55, 0x00, 'VOICE CANCEL'), (0x56, 0x00, '2WAY ROTARY SP'), (0x56, 0x01, 'DIST. + 2WAY ROTARY SP.'),
         (0x56, 0x02, 'OVERDRIVE+ 2WAY ROTARY SP.'), (0x56, 0x03, 'AMP SIM. +2WAY ROTARY SP.'), (0x57, 0x00, 'ENSEMBLE DETUNE'), (0x58, 0x00, 'AMBIENCE'), (0x5D, 0x00, 'TALKING MODULATION'),
         (0x5E, 0x00, 'LO-FI'), (0x5F, 0x00, 'DIST+DELAY'), (0x5F, 0x01, 'OVERDRIVE+DELAY'), (0x60, 0x00, 'COMP+DIST+DELAY'), (0x60, 0x01, 'COMP+OVERDRIVE+DELAY'),
         (0x61, 0x00, 'WAH+DIST+DELAY'), (0x61, 0x01, 'WAH+OVERDRIVE+DELAY'), (0x62, 0x00, 'V DISTORTION HARD'), (0x62, 0x01, 'V DISTORTION HARD+DELAY'), (0x62, 0x02, 'V DISTORTION SOFT'),
         (0x62, 0x03, 'V DISTORTION SOFT+DELAY'), (0x63, 0x00, 'DUAL ROTOR SPEAKER1'), (0x63, 0x01, 'DUAL ROTOR SPEAKER2'), (0x40, 0x00, 'THRU')]
PARTS = [TYPES[0:33], TYPES[33:66], TYPES[66:]]


def xg(*b):
    return M.xg(b[:3], b[3:])


def stimulus(s, t):
    for i, k in enumerate(M.PHRASE[:3]):
        s.note(t + i * M.STEP, 0, 60 + k, M.GATE)
    s.note(t + 3 * M.STEP, 0, 72, 0.75 - 3 * M.STEP)


def build(n):
    s = M.Song(f'xgvar_{n}', f'XG variation probe {n}')
    s.add(0.0, M.XG_ON)
    s.pc(0.6, 0, M.CLEAN_GT, msb=0, lsb=0)
    t = 1.0
    for msb, lsb, name in PARTS[n - 1]:
        s.add(t - 0.10, xg(2, 1, 0x40, msb, lsb))
        s.add(t - 0.06, xg(2, 1, 0x5A, 0))
        s.add(t - 0.04, xg(2, 1, 0x5B, 0x7F))
        s.section(t, f'{msb:02X} {lsb:02X} {name}', '', '', '')
        stimulus(s, t + 0.10)
        s.add(t + 1.15, xg(2, 1, 0x5B, 0))
        stimulus(s, t + 1.30)
        s.add(t + 2.40, xg(2, 1, 0x5B, 0x7F))
        t += STEP
    s.add(t, [0xB0, 121, 0])
    return s


def measure(paths):
    import numpy as np
    import scipy.io.wavfile as wf
    for path in paths:
        n = int(os.path.basename(path).split('_')[1].split('.')[0])
        s = build(n)
        sr, x = wf.read(path)
        x = x.astype(np.float64)
        env = np.convolve(np.abs(x.mean(1)), np.ones(64) / 64, 'same')
        off = np.argmax(env > 10 ** (-60 / 20)) / sr - 1.1

        def seg(a, b):
            return x[max(int((a + off) * sr), 0):int((b + off) * sr)]

        def db(v):
            return 20 * np.log10(np.sqrt((v ** 2).mean()) + 1e-12)

        def spec(v):
            return np.abs(np.fft.rfft(v * np.hanning(len(v))))

        def cen(v):
            sp = spec(v)
            f = np.fft.rfftfreq(len(v), 1 / sr)
            return (sp * f).sum() / (sp.sum() + 1e-12)

        def wobble(v):
            # 20 ms ごとの音量の揺れ (変調系)
            k = int(0.02 * sr)
            e = np.array([db(v[i:i + k]) for i in range(0, len(v) - k, k)])
            return np.std(np.diff(e))

        print(f'== {os.path.basename(path)} (時刻のずれ {off:+.3f} 秒)')
        print('  種類                               近さ   音量差  重心 A→B (Hz)   余韻 A→B (dB)   左右 A→B   揺れ A→B')
        for t, name, *_ in s.sections:
            A, B = seg(t + 0.1, t + 0.85), seg(t + 1.3, t + 2.05)
            TA, TB = seg(t + 0.85, t + 1.15), seg(t + 2.05, t + 2.4)
            m = min(len(A), len(B))
            A, B = A[:m], B[:m]
            a, b = A.mean(1), B.mean(1)
            sa, sb = spec(a), spec(b)
            sim = np.dot(sa, sb) / np.linalg.norm(sa) / np.linalg.norm(sb)
            lr = lambda v: db(v[:, 0]) - db(v[:, 1])
            print(f'  {name:34s} {sim:.3f}  {db(b) - db(a):+5.1f}  {cen(a):5.0f}→{cen(b):5.0f}   {db(TA.mean(1)):6.1f}→{db(TB.mean(1)):6.1f}   '
                  f'{lr(A):+4.1f}→{lr(B):+4.1f}   {wobble(a):.2f}→{wobble(b):.2f}')


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--measure':
        measure(sys.argv[2:])
        return
    outdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(M.ROOT, 'local', 'hwtest', 'xg_probe')
    os.makedirs(outdir, exist_ok=True)
    for n in (1, 2, 3):
        s = build(n)
        with open(os.path.join(outdir, f'{s.name}.mid'), 'wb') as f:
            f.write(s.smf())
    print('成功')


if __name__ == '__main__':
    main()
