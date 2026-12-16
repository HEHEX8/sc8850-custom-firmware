#!/usr/bin/env python3
"""XG の実装の深掘り: XG のメッセージを 1 項目ずつ「前 (A) と後 (B) に同じ音」で確かめる SMF と、録音を測る道具 (2026-10-25)。

XG の仕様 (MU2000 取扱説明書 2 のデータ・リスト) の中のメッセージだけで組む。項目ごとに 2 秒:
  t+0.10 A を鳴らす → t+0.85 確かめるメッセージ → t+1.00 B を鳴らす → t+1.75 元に戻す
曲は 2 本 (part = パート・ボイス・ドラム、fx = エフェクト・システム) × 頭のリセット 2 通り:
  xgon = XG System On で始める、gmon = GM System On で始める (XG モードに入ることが要るかを見る)。

    local/venv/bin/python tools/hwtest/make_xg_probe.py [出力フォルダー]          (既定 local/hwtest/xg_probe)
    local/venv/bin/python tools/hwtest/make_xg_probe.py --measure 録音.wav ...    (名前の xgprobe_<曲>_<リセット> で項目を引く)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import make_std_tests as M  # noqa: E402

ROOT = M.ROOT
C4 = 60


def xg(*b):
    return M.xg(b[:3], b[3:])


def note_ab(s, t, ch=0, key=C4, dur=0.6, chord=None):
    """A と B に同じ音 (chord なら和音)"""
    for t0 in (t + 0.1, t + 1.0):
        for k in (chord or [key]):
            s.note(t0, ch, k, dur)


def drums_ab(s, t, ch=9):
    s.drums(t + 0.1, ch)
    s.drums(t + 1.0, ch)


# 項目: (名前, 測り方, 説明, 準備 (t-0.1 に送る), 確かめるメッセージ, 元に戻す, 鳴らし方)
#   測り方: pitch (基本周波数の比) / level (音量の差) / pan (左右の差) / centroid (明るさ) / tone (A と B のスペクトルの近さ)
#           attack (立ち上がりの時間) / tail (音を止めた後の残り) / vib (基本周波数の揺れ) / low (150 Hz 未満 = キック)
def melodic(prog):
    return lambda s, t: s.pc(t, 0, prog, msb=0, lsb=0)


def items_part():
    I = []
    I.append(('voice LSB96', 'tone', 'XG のバリエーション音色: 0/0/25 NylonGtr → 0/96/25 Ukulele', melodic(M.NYLON),
              lambda s, t: s.pc(t, 0, M.NYLON, msb=0, lsb=96), melodic(0), lambda s, t: s.phrase(t + 0.1, 0) or s.phrase(t + 1.0, 0)))
    I.append(('SFX voice 64/0/49', 'tone', 'XG の SFX ボイス: ピアノ → MSB 64 / LSB 0 / PC 49 (Dog)', melodic(0),
              lambda s, t: s.pc(t, 0, 48, msb=64, lsb=0), melodic(0), lambda s, t: note_ab(s, t)))
    I.append(('drum MSB127 ch11', 'tone', 'XG のドラム・ボイス: ch11 をピアノ → MSB 127 / PC 1', lambda s, t: s.pc(t, 10, 0, msb=0, lsb=0),
              lambda s, t: s.pc(t, 10, 0, msb=127, lsb=0), lambda s, t: s.pc(t, 10, 0, msb=0, lsb=0), lambda s, t: drums_ab(s, t, 10)))
    I.append(('SFX kit MSB126 ch11', 'tone', 'XG の SFX キット: ch11 をピアノ → MSB 126 / PC 1 (SFX Kit 1)', lambda s, t: s.pc(t, 10, 0, msb=0, lsb=0),
              lambda s, t: s.pc(t, 10, 0, msb=126, lsb=0), lambda s, t: s.pc(t, 10, 0, msb=0, lsb=0), lambda s, t: drums_ab(s, t, 10)))
    I.append(('part mode DRUMS1 ch11', 'tone', 'パート・モード 08 0A 07 = 02 (パート 11 を DRUMS1)', lambda s, t: s.pc(t, 10, 0, msb=0, lsb=0),
              lambda s, t: s.add(t, xg(8, 10, 7, 2)), lambda s, t: s.add(t, xg(8, 10, 7, 0)), lambda s, t: drums_ab(s, t, 10)))
    I.append(('note shift +12', 'pitch', 'ノート・シフト 08 00 08 = 4C (+12)', melodic(0),
              lambda s, t: s.add(t, xg(8, 0, 8, 0x4C)), lambda s, t: s.add(t, xg(8, 0, 8, 0x40)), lambda s, t: note_ab(s, t)))
    I.append(('MW pitch +12', 'pitch', 'MW PITCH CONTROL 08 00 1D = 4C (+12) にしてから CC1 = 127 (A も CC1 = 127)', melodic(0),
              lambda s, t: s.add(t, xg(8, 0, 0x1D, 0x4C)),
              lambda s, t: (s.add(t, xg(8, 0, 0x1D, 0x40)), s.cc(t, 0, 1, 0)),
              lambda s, t: (s.cc(t + 0.05, 0, 1, 127), note_ab(s, t))))
    I.append(('bend pitch +12', 'pitch', 'BEND PITCH CONTROL 08 00 23 = 4C (+12)、A も B もベンド最大', melodic(0),
              lambda s, t: s.add(t, xg(8, 0, 0x23, 0x4C)),
              lambda s, t: (s.bend(t, 0, 0), s.add(t, xg(8, 0, 0x23, 0x42))),
              lambda s, t: (s.bend(t + 0.05, 0, 8191), note_ab(s, t))))
    I.append(('part volume', 'level', 'VOLUME 08 00 0B = 20', melodic(0),
              lambda s, t: s.add(t, xg(8, 0, 0x0B, 0x20)), lambda s, t: s.add(t, xg(8, 0, 0x0B, 0x64)), lambda s, t: note_ab(s, t)))
    I.append(('part pan', 'pan', 'PAN 08 00 0E = 01 (左端)', melodic(0),
              lambda s, t: s.add(t, xg(8, 0, 0x0E, 0x01)), lambda s, t: s.add(t, xg(8, 0, 0x0E, 0x40)), lambda s, t: note_ab(s, t)))
    I.append(('EG attack', 'attack', 'EG ATTACK TIME 08 00 1A = 7F (ゆっくり立ち上がる)', melodic(0),
              lambda s, t: s.add(t, xg(8, 0, 0x1A, 0x7F)), lambda s, t: s.add(t, xg(8, 0, 0x1A, 0x40)), lambda s, t: note_ab(s, t)))
    I.append(('EG release', 'tail', 'EG RELEASE TIME 08 00 1C = 7F (止めた後に長く残る)、音は 0.15 秒', melodic(0),
              lambda s, t: s.add(t, xg(8, 0, 0x1C, 0x7F)), lambda s, t: s.add(t, xg(8, 0, 0x1C, 0x40)), lambda s, t: note_ab(s, t, dur=0.15)))
    I.append(('filter cutoff', 'centroid', 'LPF CUTOFF 08 00 18 = 10 (暗く)、SawLd', melodic(M.SAW),
              lambda s, t: s.add(t, xg(8, 0, 0x18, 0x10)), lambda s, t: s.add(t, xg(8, 0, 0x18, 0x40)), lambda s, t: note_ab(s, t, key=48)))
    I.append(('vibrato', 'vib', 'VIBRATO RATE / DEPTH / DELAY 08 00 15-17 = 7F / 7F / 00', melodic(0),
              lambda s, t: [s.add(t, xg(8, 0, 0x15 + i, v)) for i, v in enumerate((0x7F, 0x7F, 0x00))],
              lambda s, t: [s.add(t, xg(8, 0, 0x15 + i, 0x40)) for i in range(3)], lambda s, t: note_ab(s, t)))
    I.append(('mono mode', 'tone', 'MONO/POLY 08 00 05 = 00 (MONO)、和音 C E G', melodic(0),
              lambda s, t: s.add(t, xg(8, 0, 5, 0)), lambda s, t: s.add(t, xg(8, 0, 5, 1)), lambda s, t: note_ab(s, t, chord=[60, 64, 67])))
    I.append(('rcv channel', 'level', 'Rcv CHANNEL 08 00 04 = 01 (パート 1 を ch2 で受ける)、ch1 で鳴らす (B は無音になるはず)', melodic(0),
              lambda s, t: s.add(t, xg(8, 0, 4, 1)), lambda s, t: s.add(t, xg(8, 0, 4, 0)), lambda s, t: note_ab(s, t)))
    I.append(('drum setup level', 'low', 'ドラム・セットアップ 1: キックの LEVEL 30 24 02 = 00', None,
              lambda s, t: s.add(t, xg(0x30, 36, 2, 0)), lambda s, t: s.add(t, xg(0, 0, 0x7D, 0)), lambda s, t: drums_ab(s, t)))
    I.append(('drum setup pitch', 'centroid', 'ドラム・セットアップ 1: スネアの PITCH COARSE 30 26 00 = 58 (+24)', None,
              lambda s, t: s.add(t, xg(0x30, 38, 0, 0x58)), lambda s, t: s.add(t, xg(0, 0, 0x7D, 0)), lambda s, t: drums_ab(s, t)))
    I.append(('drum setup pan', 'pan', 'ドラム・セットアップ 1: スネアとハットの PAN 30 26 04 / 30 2A 04 = 01 (左端)', None,
              lambda s, t: (s.add(t, xg(0x30, 38, 4, 1)), s.add(t, xg(0x30, 42, 4, 1))), lambda s, t: s.add(t, xg(0, 0, 0x7D, 0)),
              lambda s, t: drums_ab(s, t)))
    I.append(('drum NRPN level', 'low', 'XG のドラムの NRPN: キックの LEVEL 1A 24 = 00 (ch10)', None,
              lambda s, t: s.nrpn(t, 9, 0x1A, 36, 0), lambda s, t: s.add(t, xg(0, 0, 0x7D, 0)), lambda s, t: drums_ab(s, t)))
    return I


def items_fx():
    I = []
    hit = lambda s, t: [s.note(t0, 0, k, 0.15) for t0 in (t + 0.1, t + 1.0) for k in (60, 64, 67)]
    I.append(('reverb off', 'tail', 'リバーブ 02 01 00 = 00 00 (NO EFFECT)、送り 127 の和音を短く', lambda s, t: (melodic(0)(s, t), s.cc(t, 0, 91, 127)),
              lambda s, t: s.add(t, xg(2, 1, 0, 0, 0)), lambda s, t: (s.add(t, xg(2, 1, 0, 1, 0)), s.cc(t, 0, 91, 40)), hit))
    I.append(('reverb return 0', 'tail', 'REVERB RETURN 02 01 0C = 00、送り 127 の和音を短く', lambda s, t: (melodic(0)(s, t), s.cc(t, 0, 91, 127)),
              lambda s, t: s.add(t, xg(2, 1, 0x0C, 0)), lambda s, t: (s.add(t, xg(2, 1, 0x0C, 0x40)), s.cc(t, 0, 91, 40)), hit))
    I.append(('chorus flanger', 'tone', 'コーラス 02 01 20: NO EFFECT → FLANGER (43 00)、送り 127', lambda s, t: (melodic(M.SAW)(s, t), s.cc(t, 0, 93, 127), s.add(t, xg(2, 1, 0x20, 0, 0))),
              lambda s, t: s.add(t, xg(2, 1, 0x20, 0x43, 0)), lambda s, t: (s.add(t, xg(2, 1, 0x20, 0x41, 0)), s.cc(t, 0, 93, 0)),
              lambda s, t: note_ab(s, t, key=48)))
    I.append(('variation delay SYSTEM', 'tail', 'ヴァリエーション DELAY L,C,R (05 00)、SYSTEM 接続 (02 01 5A = 01)、B の前に CC94 = 127', lambda s, t: (melodic(0)(s, t), s.add(t, xg(2, 1, 0x40, 5, 0)), s.add(t + 0.02, xg(2, 1, 0x5A, 1)), s.cc(t, 0, 94, 0)),
              lambda s, t: s.cc(t, 0, 94, 127), lambda s, t: (s.cc(t, 0, 94, 0), s.add(t, xg(2, 1, 0x5A, 0))), hit))
    I.append(('variation dist INSERTION', 'centroid', 'ヴァリエーション DISTORTION (49 00)、INSERTION 接続、02 01 5B: 7F → 00 (パート 1)', lambda s, t: (melodic(M.CLEAN_GT)(s, t), s.add(t, xg(2, 1, 0x40, 0x49, 0)), s.add(t + 0.03, xg(2, 1, 0x5A, 0)), s.add(t + 0.04, xg(2, 1, 0x5B, 0x7F))),
              lambda s, t: s.add(t, xg(2, 1, 0x5B, 0)), lambda s, t: s.add(t, xg(2, 1, 0x5B, 0x7F)), lambda s, t: s.phrase(t + 0.1, 0) or s.phrase(t + 1.0, 0)))
    I.append(('variation tremolo INSERTION', 'tone', 'ヴァリエーション TREMOLO (46 00)、INSERTION 接続でパート 1 へ', lambda s, t: (melodic(0)(s, t), s.add(t, xg(2, 1, 0x40, 0x46, 0)), s.add(t + 0.03, xg(2, 1, 0x5B, 0x7F))),
              lambda s, t: s.add(t, xg(2, 1, 0x5B, 0)), lambda s, t: s.add(t, xg(2, 1, 0x5B, 0x7F)), lambda s, t: note_ab(s, t, dur=0.7)))
    I.append(('insertion 1 dist', 'centroid', 'インサーション・エフェクト 1 (03 00 00 = 49 00 DISTORTION)、03 00 0C: 7F → 00 (パート 1)', lambda s, t: (melodic(M.CLEAN_GT)(s, t), s.add(t, xg(3, 0, 0, 0x49, 0)), s.add(t + 0.03, xg(3, 0, 0x0C, 0x7F))),
              lambda s, t: s.add(t, xg(3, 0, 0x0C, 0)), lambda s, t: s.add(t, xg(3, 0, 0x0C, 0x7F)), lambda s, t: s.phrase(t + 0.1, 0) or s.phrase(t + 1.0, 0)))
    I.append(('master transpose +12', 'pitch', 'TRANSPOSE 00 00 06 = 4C (+12)', melodic(0),
              lambda s, t: s.add(t, xg(0, 0, 6, 0x4C)), lambda s, t: s.add(t, xg(0, 0, 6, 0x40)), lambda s, t: note_ab(s, t)))
    I.append(('master tune +100c', 'pitch', 'MASTER TUNE 00 00 00 = 00 07 0E 08 (+100 セント)', melodic(0),
              lambda s, t: s.add(t, xg(0, 0, 0, 0, 7, 0x0E, 8)), lambda s, t: s.add(t, xg(0, 0, 0, 0, 4, 0, 0)), lambda s, t: note_ab(s, t)))
    I.append(('master volume', 'level', 'MASTER VOLUME 00 00 04 = 20', melodic(0),
              lambda s, t: s.add(t, xg(0, 0, 4, 0x20)), lambda s, t: s.add(t, xg(0, 0, 4, 0x7F)), lambda s, t: note_ab(s, t)))
    I.append(('drum setup reset', 'low', 'DRUM SETUP RESET 00 00 7D = 00: 先にキックの LEVEL を 0 (30 24 02) にしておき、B の前に戻す', lambda s, t: s.add(t, xg(0x30, 36, 2, 0)),
              lambda s, t: s.add(t, xg(0, 0, 0x7D, 0)), lambda s, t: None, lambda s, t: drums_ab(s, t)))
    return I


SETS = {'part': items_part, 'fx': items_fx}
RESETS = {'xgon': ('XG System On', M.XG_ON), 'gmon': ('GM System On', M.GM_ON)}


def build(setname, reset):
    s = M.Song(f'xgprobe_{setname}_{reset}', f'XG probe {setname} {reset}')
    s.add(0.0, RESETS[reset][1])
    t = 1.0
    for name, how, desc, prep, msg, undo, play in SETS[setname]():
        if prep:
            prep(s, t - 0.1)
        s.section(t, name, desc, how, '')
        play(s, t)
        msg(s, t + 0.85)
        undo(s, t + 1.75)
        t += 2.0
    s.add(t, [0xB0, 121, 0])
    return s


def measure(paths):
    import numpy as np
    import scipy.io.wavfile as wf
    import scipy.signal as ss
    for path in paths:
        base = os.path.basename(path).split('.')[0]
        _, setname, reset = base.split('_')[:3]
        s = build(setname, reset)
        sr, x = wf.read(path)
        x = x.astype(np.float64)
        mono = x.mean(1)
        env = np.convolve(np.abs(mono), np.ones(64) / 64, 'same')
        off = np.argmax(env > 10 ** (-60 / 20)) / sr - 1.1          # 最初の音 = 最初の項目の A (1.1 秒)
        lp = ss.butter(4, 150, 'low', fs=sr, output='sos')

        def seg(a, b):
            return x[max(int((a + off) * sr), 0):int((b + off) * sr)]

        def db(v):
            return 20 * np.log10(np.sqrt((v ** 2).mean()) + 1e-12)

        def f0(v, lo=60, hi=1500):
            v = v - v.mean()
            c = np.correlate(v, v, 'full')[len(v) - 1:]
            a, b = int(sr / hi), int(sr / lo)
            i = a + np.argmax(c[a:b])
            return sr / i

        def f0s(v, w=0.04):
            n = int(w * sr)
            return np.array([f0(v[i:i + n]) for i in range(0, len(v) - n, n // 2)])

        def cen(v):
            sp = np.abs(np.fft.rfft(v * np.hanning(len(v))))
            f = np.fft.rfftfreq(len(v), 1 / sr)
            return (sp * f).sum() / (sp.sum() + 1e-12)

        def attack(v):
            e = np.convolve(np.abs(v), np.ones(160) / 160, 'same')
            return np.argmax(e > e.max() * 0.5) / sr

        print(f'== {base} (時刻のずれ {off:+.3f} 秒)')
        for t, name, desc, how, _ in s.sections:
            A, B = seg(t + 0.1, t + 0.8), seg(t + 1.0, t + 1.7)
            a, b = A.mean(1), B.mean(1)
            if how == 'pitch':
                fa, fb = np.median(f0s(a[:int(0.4 * sr)])), np.median(f0s(b[:int(0.4 * sr)]))
                r = f'{fa:.1f} → {fb:.1f} Hz (比 {fb / fa:.3f})'
            elif how == 'level':
                r = f'{db(a):.1f} → {db(b):.1f} dB'
            elif how == 'pan':
                lr = lambda v: db(v[:, 0]) - db(v[:, 1])
                r = f'L-R {lr(A):+.1f} → {lr(B):+.1f} dB'
            elif how == 'centroid':
                r = f'{cen(a):.0f} → {cen(b):.0f} Hz'
            elif how == 'attack':
                r = f'半分の大きさまで {attack(a) * 1000:.0f} → {attack(b) * 1000:.0f} ms'
            elif how == 'tail':
                ta, tb = seg(t + 0.4, t + 0.85).mean(1), seg(t + 1.3, t + 1.75).mean(1)
                r = f'止めた後 {db(ta):.1f} → {db(tb):.1f} dB'
            elif how == 'vib':
                fa, fb = f0s(a), f0s(b)
                r = f'揺れ (標準偏差) {np.std(fa):.1f} → {np.std(fb):.1f} Hz'
            elif how == 'low':
                r = f'150 Hz 未満 {db(ss.sosfilt(lp, a)):.1f} → {db(ss.sosfilt(lp, b)):.1f} dB'
            else:
                n = min(len(a), len(b))
                SA, SB = np.abs(np.fft.rfft(a[:n])), np.abs(np.fft.rfft(b[:n]))
                r = f'A と B の近さ {np.dot(SA, SB) / np.linalg.norm(SA) / np.linalg.norm(SB):.3f} (重心 {cen(a):.0f} → {cen(b):.0f} Hz、{db(a):.1f} → {db(b):.1f} dB)'
            print(f'  {t:5.1f} {name:28s} {r}')


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--measure':
        measure(sys.argv[2:])
        return
    outdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'local', 'hwtest', 'xg_probe')
    os.makedirs(outdir, exist_ok=True)
    lines = ['# XG の実装の深掘り (tools/hwtest/make_xg_probe.py)', '',
             '項目ごとに 2 秒: t+0.10 に A、t+0.85 に確かめるメッセージ、t+1.00 に B (A と同じ音)、t+1.75 に元に戻す。',
             'xgon = XG System On で始める、gmon = GM System On で始める。', '']
    for setname in SETS:
        for reset in RESETS:
            s = build(setname, reset)
            with open(os.path.join(outdir, f'{s.name}.mid'), 'wb') as f:
                f.write(s.smf())
        lines += [f'## {setname}', '', '| 秒 | 項目 | 測り方 | 中身 |', '|---|---|---|---|']
        lines += [f'| {t:.0f} | {n} | {h} | {d} |' for t, n, d, h, _ in build(setname, 'xgon').sections]
        lines.append('')
    with open(os.path.join(outdir, 'README.md'), 'w') as f:
        f.write('\n'.join(lines))
    print('成功')


if __name__ == '__main__':
    main()
