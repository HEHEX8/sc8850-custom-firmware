#!/usr/bin/env python3
"""Chorus 系の効果を、遅れの時間変化として測る (第 112 回)。

原音は左いっぱい (パン 0)。8850 の Chorus の入力はモノラルの和なので、右のチャンネルは効果音だけになる (MU1000 も確かめる: 送り 0 の右は無音のはず)。
刺激: ch10 の Metronome Click (鍵 33、鋭い) を 0.1 秒おきに。最初の 6 発は送り 0 (原音の型を取る)、そのあと送り 127。
1 発ごとに、右の 90 ms と原音の型の相互相関の包絡線 (帯域を切らない、ヒルベルト) の山の位置 → 遅れ (ms) と、その振幅の比。
遅れの並びに正弦波を当てはめて: 平均の遅れ、LFO の速さ (Hz)、揺れの深さ (山から谷、ms)。大きさは効果音 (右) と原音 (左) のエネルギーの比 (dB)。
Feedback は、主な山から遅れ 1 つ分あとの山の振幅の比 (粗い: 0 でも 0.06〜0.13 出る)。
入力をステレオで扱う種類 (MU1000 の CHORUS4 / CELESTE4 / FLANGER1〜3 / ENS DETUNE) は、左の原音の効果音が左にしか出ないので測れない。
MU1000 の Dry Level 0 も、Variation の Insertion (Dry/Wet = W) も、ドラムのパートでは効果音だけにならなかった (2026-10-22)。

    from cho_meas import measure
    measure(name, extra, devs=('mu', 'sc'), reset=D.XG_ON)   → {dev: {...}}
"""
import numpy as np
import dual as D
import measure as M

KEY = 0x21
GAP = 0.1
NDRY, NWET = 6, 60
WIN = 0.09                  # Feedback の 2 回目 (遅れの 2 倍) まで入るように


def drum_setup(xg=True):
    s = [bytes.fromhex('b9 00 7f'), bytes.fromhex('b9 20 00'), bytes.fromhex('c9 00'), bytes.fromhex('b9 5b 00'), bytes.fromhex('b9 5d 00'),
         bytes.fromhex('b9 5e 00'), bytes.fromhex('b9 07 7f'), bytes.fromhex('b9 0a 00')]
    if xg:   # 鍵ごと: パンはパートなり (64)、Reverb 0、Chorus 127、Variation 0
        s += [D.xg((0x30, KEY, 0x0e), 0x40), D.xg((0x30, KEY, 0x05), 0), D.xg((0x30, KEY, 0x06), 0x7f), D.xg((0x30, KEY, 0x07), 0)]
    else:    # GS: NRPN 1C (パン) / 1D (Reverb) / 1E (Chorus)
        for msb, v in ((0x1c, 0x40), (0x1d, 0), (0x1e, 0x7f)):
            s += [bytes([0xb9, 0x63, msb]), bytes([0xb9, 0x62, KEY]), bytes([0xb9, 0x06, v])]
    return s


def events(extra, xg=True):
    ev = [(-1.6 + 0.01 * k, m) for k, m in enumerate(drum_setup(xg))] + [(-1.2 + 0.02 * k, m) for k, m in enumerate(extra)]
    t = 0.0
    for k in range(NDRY + NWET):
        if k == NDRY:
            ev.append((t - 0.05, bytes.fromhex('b9 5d 7f')))
        ev += [(t, bytes([0x99, KEY, 0x7f])), (t + 0.02, bytes([0x89, KEY, 0]))]
        t += GAP
    return ev


def env_xcorr(seg, tmpl):
    n = 1
    while n < len(seg) + len(tmpl):
        n *= 2
    c = np.fft.irfft(np.fft.rfft(seg, n) * np.conj(np.fft.rfft(tmpl, n)), n)[:len(seg)]
    C = np.fft.fft(c, 2 * len(c))
    C[len(c):] = 0
    C[1:len(c)] *= 2
    return np.abs(np.fft.ifft(C)[:len(c)])


def analyse(a):
    L, R = a[:, 0], a[:, 1]
    t0 = M.onset(L, 0.32)          # MARK の 0.4 秒後から刺激
    sr = M.SR
    w = int(WIN * sr)
    s0 = int(t0 * sr) - int(0.002 * sr)
    tmpl = np.mean([L[s0 + int(k * GAP * sr):s0 + int(k * GAP * sr) + int(0.006 * sr)] for k in range(1, NDRY)], 0)
    dry_e = np.mean([np.sum(L[s0 + int(k * GAP * sr):s0 + int(k * GAP * sr) + w] ** 2) for k in range(1, NDRY)])
    leak = np.mean([np.sum(R[s0 + int(k * GAP * sr):s0 + int(k * GAP * sr) + w] ** 2) for k in range(1, NDRY)])
    norm = np.sum(tmpl ** 2)
    rows = []
    for k in range(NDRY + 4, NDRY + NWET):
        s = s0 + int(k * GAP * sr)
        seg = R[s:s + w]
        e = env_xcorr(seg, tmpl)
        i = int(np.argmax(e))
        if 0 < i < len(e) - 1:     # 放物線で山の位置を細かく
            y0, y1, y2 = e[i - 1], e[i], e[i + 1]
            di = 0.5 * (y0 - y2) / (y0 - 2 * y1 + y2 + 1e-30)
        else:
            di = 0.0
        d = (i + di) / sr * 1000
        j2 = int(round(2 * (i + di)))          # 遅れ 1 つ分あと (Feedback の 2 回目の通り)
        lo, hi = max(i + 3, j2 - 8), min(len(e), j2 + 9)
        fb = float(e[lo:hi].max() / e[i]) if hi > lo else 0.0
        rows.append((k * GAP, d, e[i] / norm, np.sum(seg ** 2), fb))
    rows = np.array(rows)
    t, d = rows[:, 0], rows[:, 1]
    best = (np.inf, 0, 0, 0)
    for f in np.arange(0.05, 5.0, 0.01):
        X = np.column_stack([np.ones_like(t), np.sin(2 * np.pi * f * t), np.cos(2 * np.pi * f * t)])
        c, res, *_ = np.linalg.lstsq(X, d, rcond=None)
        r = np.sum((X @ c - d) ** 2)
        if r < best[0]:
            best = (r, f, c[0], 2 * np.hypot(c[1], c[2]))
    return dict(delay_ms=round(float(best[2]), 3), lfo_hz=round(float(best[1]), 3), depth_ms=round(float(best[3]), 3),
                fit_rms_ms=round(float(np.sqrt(best[0] / len(t))), 3), gain=round(float(np.median(rows[:, 2])), 4),
                level_db=round(float(10 * np.log10(np.median(rows[:, 3]) / dry_e)), 2), leak_db=round(float(10 * np.log10(leak / dry_e + 1e-20)), 1),
                fb=round(float(np.median(rows[:, 4])), 3), d_min=round(float(d.min()), 3), d_max=round(float(d.max()), 3))


def measure(name, extra, devs=('mu', 'sc'), reset=D.XG_ON):
    r = D.run(name, events(extra, reset != D.GS_RESET), (NDRY + NWET) * GAP + 0.3, setup_wait=2.5, devs=devs, reset=reset)
    return {dev: analyse(r[dev]) for dev in devs}


if __name__ == '__main__':
    import sys
    import json
    ty = sys.argv[1:] or ['41', '00']
    out = measure('chomeas_test', [D.xg((2, 1, 0x20), int(ty[0], 16), int(ty[1], 16))])
    print(json.dumps(out, indent=1))
