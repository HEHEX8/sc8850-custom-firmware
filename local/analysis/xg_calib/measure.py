#!/usr/bin/env python3
"""校正の測り方 (第 111 回)。dual.run の録音 (MARK の立ち上がりが 0 秒) から測る。"""
import numpy as np

SR = 32000


def mono(a):
    return a.mean(1)


def onset(x, start, th_db=-30):
    """start 秒より後で、最大から th_db の所を初めて越える時刻 (秒)"""
    s = int(start * SR)
    seg = np.abs(x[s:s + SR * 2])
    th = seg.max() * 10 ** (th_db / 20)
    return start + int(np.argmax(seg > th)) / SR


def edc(x, t0, secs):
    """t0 秒からの Schroeder の減衰曲線 (dB、10 ms ごと)"""
    s = int(t0 * SR)
    e = x[s:s + int(secs * SR)] ** 2
    c = np.cumsum(e[::-1])[::-1]
    c = 10 * np.log10(c / c[0] + 1e-20)
    return c[::320]


def rt60(x, t0, secs, lo=-5, hi=-25, tail_from=0.0):
    """減衰曲線の lo〜hi dB の傾きから RT60 (秒)。tail_from 秒より後だけで当てはめる (直接音を除く)"""
    c = edc(x, t0 + tail_from, secs)
    t = np.arange(len(c)) * 0.01
    k = (c <= lo) & (c >= hi)
    if k.sum() < 5:
        return float('nan')
    a, b = np.polyfit(t[k], c[k], 1)
    return -60 / a


def band_energy_db(x, t0, t1, lo, hi):
    s, e = int(t0 * SR), int(t1 * SR)
    X = np.abs(np.fft.rfft(x[s:e] * np.hanning(e - s))) ** 2
    f = np.fft.rfftfreq(e - s, 1 / SR)
    return 10 * np.log10(X[(f >= lo) & (f < hi)].sum() + 1e-20)


def level_db(x, t0, t1):
    s, e = int(t0 * SR), int(t1 * SR)
    return 10 * np.log10(np.mean(x[s:e] ** 2) + 1e-20)


def decay(x, t0, secs, noise_secs=1.0):
    """t0 からの 10 ms ごとのエネルギー (雑音の床を引いたもの) と、床の 6 dB 上で打ち切った長さ。床は録音の最後 noise_secs 秒"""
    s = int(t0 * SR)
    e = x[s:s + int(secs * SR)] ** 2
    n = len(e) // 320
    e = e[:n * 320].reshape(n, 320).mean(1)
    floor = np.mean(x[-int(noise_secs * SR):] ** 2)
    keep = np.nonzero(e > 4 * floor)[0]
    end = int(keep.max()) + 1 if len(keep) else 1
    return np.maximum(e[:end] - floor, 1e-20), floor


def rt60n(x, t0, secs, lo=-5, hi=-20, tail_from=0.0):
    """雑音の床を引いた Schroeder の曲線の lo〜hi dB の傾きから RT60。届く深さ (dB) も返す"""
    e, _ = decay(x, t0 + tail_from, secs)
    c = np.cumsum(e[::-1])[::-1]
    c = 10 * np.log10(c / c[0])
    t = np.arange(len(c)) * 0.01
    k = (c <= lo) & (c >= hi)
    depth = float(c[-1]) if len(c) else 0.0
    if k.sum() < 4:
        return float('nan'), depth
    a, _ = np.polyfit(t[k], c[k], 1)
    return -60 / a, depth


def bandpass(x, lo, hi):
    """FFT で帯域を切る。端の回り込みを避けて、長さを倍に 0 を足してから"""
    n = 2 * len(x)
    X = np.fft.rfft(x, n)
    f = np.fft.rfftfreq(n, 1 / SR)
    X[(f < lo) | (f >= hi)] = 0
    return np.fft.irfft(X, n)[:len(x)]


def reverb_stats(x, t, secs=6.0):
    """t = 直接音の立ち上がり。RT60 (全体、低 125-500 / 中 500-2k / 高 2k-8k)、届いた深さ、直接音に対する残響 (dB: 80 ms 以降 / 0-30 ms)、
    残響の立ち上がり (直接音の 30 ms 後から、帯域 1-4 kHz の包絡線の極大までの遅れ、ms)"""
    out = {}
    out['rt'], out['depth'] = rt60n(x, t, secs, tail_from=0.08)
    for name, lo, hi in (('rt_lo', 125, 500), ('rt_mid', 500, 2000), ('rt_hi', 2000, 8000)):
        out[name] = rt60n(bandpass(x, lo, hi), t, secs, tail_from=0.08)[0]
    out['dr'] = level_db(x, t + 0.08, t + secs) - level_db(x, t, t + 0.03) + 10 * np.log10((secs - 0.08) / 0.03)
    return out


def env10(x, t, secs):
    s = int(t * SR)
    e = x[s:s + int(secs * SR)] ** 2
    n = len(e) // 320
    return e[:n * 320].reshape(n, 320).mean(1)


def wet_env(wet, dry, secs, floor_secs=1.0, tw=None, td=None):
    """直接音の立ち上がりで合わせ、10 ms ごとのエネルギーで送り 0 (dry) を差し引いた残響だけの包絡線と、録音の床。
    立ち上がり tw / td は全帯域で求めたものを渡す (帯域を切った音では印の尾に引っかかる)"""
    tw = onset(wet, 0.25) if tw is None else tw
    td = onset(dry, 0.25) if td is None else td
    ew, ed = env10(wet, tw, secs), env10(dry, td, secs)
    n = min(len(ew), len(ed))
    floor = np.mean(wet[-int(floor_secs * SR):] ** 2)
    return np.maximum(ew[:n] - ed[:n], 0.0), floor, float(np.mean(ed[:3]))


def wet_stats(wet, dry, secs=6.0):
    """残響だけの包絡線から: RT60 (床の 6 dB 上で打ち切り、-5〜-25 dB の傾き)、大きさ (30 ms 以降の残響の総エネルギー / 直接音の最初の 30 ms、dB)、
    包絡線が極大になる時刻 (ms、立ち上がりの目安)。帯域ごと (低 125-500 / 中 500-2k / 高 2k-8k) の RT60 も"""
    out = {}
    tw, td = onset(wet, 0.25), onset(dry, 0.25)
    for name, lo, hi in (('', 0, 16000), ('_lo', 125, 500), ('_mid', 500, 2000), ('_hi', 2000, 8000)):
        w = bandpass(wet, lo, hi) if hi < 16000 else wet
        d = bandpass(dry, lo, hi) if hi < 16000 else dry
        e, floor, direct = wet_env(w, d, secs, tw=tw, td=td)
        keep = np.nonzero(e > 4 * floor)[0]
        end = int(keep.max()) + 1 if len(keep) else 1
        e = np.maximum(e[3:end] - floor, 1e-20)
        if len(e) < 5:
            out['rt' + name] = float('nan')
            if not name:
                out.update(depth=0.0, level=float('nan'), peak_ms=float('nan'))
            continue
        c = np.cumsum(e[::-1])[::-1]
        c = 10 * np.log10(c / c[0])
        t = np.arange(len(c)) * 0.01
        k = (c <= -5) & (c >= -25)
        out['rt' + name] = float(-60 / np.polyfit(t[k], c[k], 1)[0]) if k.sum() >= 4 else float('nan')
        if not name:
            out['depth'] = float(c[-1]) if len(c) else 0.0
            out['level'] = float(10 * np.log10(e.sum() / (direct * 3) + 1e-20))
            out['peak_ms'] = float(10 * (3 + int(np.argmax(e[:50]))))
    return out
