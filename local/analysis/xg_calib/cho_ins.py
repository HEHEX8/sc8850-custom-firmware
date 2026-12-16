#!/usr/bin/env python3
"""MU1000 だけ: Chorus 系の種類を Variation の Insertion (ch1 のメロディーのパート、Dry/Wet = W) で鳴らして、遅れの時間変化を測る (第 112 回)。
入力をステレオで扱う種類 (CHORUS4 / CELESTE4 / FLANGER1〜3 / ENS DETUNE) はシステムの Chorus では左の原音の効果音が右に出ず測れなかった。
ドラムのパートでは Insertion が効かなかった (第 112 回) ので、ch1 の Woodblock (PC 115) を使う。
最初の NDRY 発は Variation = NO EFFECT (原音)、そこで種類と P1〜 と P10 = W に替え、0.4 秒あけて効果音だけを打つ。左のチャンネルを cho_meas.analyse と同じ物差しで。

    local/venv/bin/python cho_ins.py MSBLSB [P番号=値 ...]      → 標準出力
"""
import sys
import numpy as np
import dual as D
import cho_meas as CM
import measure as M

SHIFT = 0.4
KEY = 79


def events(msb, lsb, params=()):
    # Variation の Insertion (02 01 5A / 5B) は効かなかった (第 112 回) ので、Insertion 1 のブロック (03 00) を使う。
    # 種類と P1〜 と P10 = W は最初に入れ、パートの割り当て (03 00 0C) を最初の NDRY 発のあとで ch1 に (それまでは 7F = 切)
    s = [D.xg((2, 1, 0x40), 0, 0), D.xg((3, 0, 0x0c), 0x7f), D.xg((3, 0, 0), msb, lsb)] + [D.xg((3, 0, 1 + p), v) for p, v in params] + \
        [D.xg((3, 0, 0x0b), 0x7f), bytes.fromhex('c0 73'), bytes.fromhex('b0 0a 00'),
         bytes.fromhex('b0 5b 00'), bytes.fromhex('b0 5d 00'), bytes.fromhex('b0 5e 00'), bytes.fromhex('b0 07 7f')]
    ev = [(-1.6 + 0.02 * k, m) for k, m in enumerate(s)]
    t = 0.0
    for k in range(CM.NDRY + CM.NWET):
        if k == CM.NDRY:
            ev += [(t, D.xg((3, 0, 0x0c), 0))]
            t += SHIFT
        ev += [(t, bytes([0x90, KEY, 0x7f])), (t + 0.02, bytes([0x80, KEY, 0]))]
        t += CM.GAP
    return ev


def analyse(a):
    """cho_meas.analyse の左のチャンネル版 (Dry/Wet = W なので左は効果音だけ)。原音の型は最初の NDRY 発の左"""
    b = a.copy()
    b[:, 1] = a[:, 0]
    L = a[:, 0]
    t0 = M.onset(L, 0.32)
    sr = M.SR
    s0 = int(t0 * sr) - int(0.002 * sr)
    out = []
    tmpl = np.mean([L[s0 + int(k * CM.GAP * sr):s0 + int(k * CM.GAP * sr) + int(0.006 * sr)] for k in range(1, CM.NDRY)], 0)
    dry_e = np.mean([np.sum(L[s0 + int(k * CM.GAP * sr):s0 + int(k * CM.GAP * sr) + int(CM.WIN * sr)] ** 2) for k in range(1, CM.NDRY)])
    norm = np.sum(tmpl ** 2)
    rows = []
    for k in range(CM.NDRY + 4, CM.NDRY + CM.NWET):
        s = s0 + int((k * CM.GAP + SHIFT) * sr)
        seg = L[s:s + int(CM.WIN * sr)]
        e = CM.env_xcorr(seg, tmpl)
        i = int(np.argmax(e))
        di = 0.5 * (e[i - 1] - e[i + 1]) / (e[i - 1] - 2 * e[i] + e[i + 1] + 1e-30) if 0 < i < len(e) - 1 else 0.0
        rows.append((k * CM.GAP, (i + di) / sr * 1000, np.sum(seg ** 2)))
    rows = np.array(rows)
    t, d = rows[:, 0], rows[:, 1]
    best = (np.inf, 0, 0, 0)
    for f in np.arange(0.05, 5.0, 0.01):
        X = np.column_stack([np.ones_like(t), np.sin(2 * np.pi * f * t), np.cos(2 * np.pi * f * t)])
        c, *_ = np.linalg.lstsq(X, d, rcond=None)
        r = np.sum((X @ c - d) ** 2)
        if r < best[0]:
            best = (r, f, c[0], 2 * np.hypot(c[1], c[2]))
    return dict(delay_ms=round(float(best[2]), 2), lfo_hz=round(float(best[1]), 3), depth_ms=round(float(best[3]), 2),
                fit_rms_ms=round(float(np.sqrt(best[0] / len(t))), 2), d_min=round(float(d.min()), 2), d_max=round(float(d.max()), 2),
                level_db=round(float(10 * np.log10(np.median(rows[:, 2]) / dry_e)), 2))


def measure(name, msb, lsb, params=()):
    r = D.run(name, events(msb, lsb, params), (CM.NDRY + CM.NWET) * CM.GAP + SHIFT + 0.3, setup_wait=2.5, devs=('mu',))
    return analyse(r['mu'])


if __name__ == '__main__':
    t = sys.argv[1]
    ps = [tuple(int(x) for x in a.split('=')) for a in sys.argv[2:]]
    print(measure('choins_' + t, int(t[:2], 16), int(t[2:], 16), ps))
