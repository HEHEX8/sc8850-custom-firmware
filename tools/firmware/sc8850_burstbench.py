#!/usr/bin/env python3
"""ノート・オンの塊の処理時間を短い合成の試験で測る (2026-10-21、発音の遅れのチューンナップ用)。エミュで、USB の 4 ポートに:
  GS リセット → 63 パートを音色 PROG に、D16 (ポート 3 ch 15) を Piano 1 → (steal なら) 63 パートで HOLD 音ずつ伸ばしてボイスを埋める →
  0.5 s ごとに N パートへ同時にノート・オン、その直後に D16 の目印 (鍵 108) → 0.25 s 後にノート・オフ、を REPS 回。
目印の遅れ = その時刻から XP のキー・オン (sc8850_latency.py と同じ判定) まで = N 音の塊を処理し終えるまで。1 音あたり = 遅れ / N。

    local/venv/bin/python tools/firmware/sc8850_burstbench.py [--image IMAGE.bin] [--n 32] [--reps 8] [--mode steal|free] [--prog 48]
    (--patch FILE: xptrace の progpatch 行を先に)
"""
import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_latency as L  # noqa: E402

SR = 32000


def parts():
    """(port, ch) of the 63 parts other than D16, rhythm channels (ch 10) skipped: 60 melodic parts"""
    return [(p, c) for p in range(4) for c in range(16) if (p, c) != (3, 15) and c != 9]


def script(n, reps, mode, prog, hold, gap=0.5):
    ev = []
    at = lambda s, line: ev.append((int(s * SR), line))
    gs = 'f0 41 10 42 12 40 00 7f 00 41 f7'
    for p in range(4):
        at(0.1, f'midip {p} {gs}')
    ps = parts()
    for i, (p, c) in enumerate(ps):
        at(0.5 + 0.002 * i, f'midip {p} {0xc0 | c:02x} {prog:02x}')
        at(0.5 + 0.002 * i, f'midip {p} {0xb0 | c:02x} 07 64')
    at(0.7, 'midip 3 cf 00')
    t = 1.0
    if mode == 'steal':                     # every part holds HOLD notes: more voices than 128 with a 2-partial tone
        for i, (p, c) in enumerate(ps):
            for k in range(hold):
                at(t + 0.003 * i, f'midip {p} {0x90 | c:02x} {36 + 2 * k + (i % 12):02x} 50')
        t += 1.0
    probes = []
    for r in range(reps):
        burst = ps[:n]
        key = 60 + (r % 12)
        for p, c in burst:
            at(t, f'midip {p} {0x90 | c:02x} {key:02x} 64')
        at(t, f'midip 3 9f {L.PROBE_KEY:02x} 7f')
        probes.append(int(t * SR))
        for p, c in burst:
            at(t + 0.25, f'midip {p} {0x80 | c:02x} {key:02x} 00')
        at(t + 0.25, f'midip 3 8f {L.PROBE_KEY:02x} 00')
        t += gap
    ev.sort(key=lambda e: e[0])
    out, now = ['writes 1'], 0
    for s, line in ev:
        if s > now:
            out.append(f'wait {s - now}')
            now = s
        out.append(line)
    out.append('wait 16000')
    return out, probes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--image')
    ap.add_argument('--patch')
    ap.add_argument('--n', type=int, default=32)
    ap.add_argument('--reps', type=int, default=8)
    ap.add_argument('--mode', choices=['steal', 'free'], default='steal')
    ap.add_argument('--prog', type=int, default=48, help='tone of the 60 parts (default 48 = Strings, 2 partials)')
    ap.add_argument('--hold', type=int, default=2)
    ap.add_argument('--gap', type=float, default=0.5, help='seconds between bursts (2 with --prog 0: voices really free)')
    a = ap.parse_args()
    if a.image:
        import sc8850_bench as B
        L.ROMS = B.emu_roms(a.image)
    prefix = open(a.patch).read().splitlines() if a.patch else []
    lines, probes = script(a.n, a.reps, a.mode, a.prog, a.hold, a.gap)
    ons, _ = L.run(lines, prefix)
    lat = []
    for t in np.array(probes) + L.BOOT:
        i = np.searchsorted(ons, t)
        lat.append((ons[i] - t) / SR * 1000 if i < len(ons) else np.nan)
    lat = np.array(lat)
    ok = lat[~np.isnan(lat)]
    if not len(ok):
        print('答えなし')
        return
    print(f'{a.mode} n={a.n}: 遅れ ms 中央値 {np.median(ok):.2f} 最大 {ok.max():.2f}  1 音あたり {np.median(ok) / a.n:.3f} ms  '
          f'(各回 {" ".join(f"{x:.1f}" for x in lat)})')


if __name__ == '__main__':
    main()
