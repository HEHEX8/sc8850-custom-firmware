#!/usr/bin/env python3
"""負荷のかかった SC-8850 のノート・オンの遅れをエミュで測る。USB のポート A で曲を鳴らしながら、--every 秒ごとに探り音
(ポート B のパート 1、キー 108、Piano 1) を弾く。探り音ごとの遅れは、その MIDI のメッセージから、XP チップが探り音のボイスを
キー・オンするまでの時間 (バンク 0x1200 への最初の音程の書き込み 0x3a510、その後にそのボイスのバンク 0x0000 へのキー・オンの書き込み)。
探り音の前後の、SERV のボイスの見回りの間隔 (公称 10 ms) も出す。

    local/venv/bin/python tools/firmware/sc8850_latency.py SONG.mid [--every 0.25] [--to SECONDS]
    local/venv/bin/python tools/firmware/sc8850_latency.py --idle 10
    ... [--image IMAGE.bin]   (純正の代わりに使うプログラムの像)
    ... [--probe P,C]         (探り音のパート。曲が使うパートなら乗っ取る: そのノートを捨て、Piano 1 にする)
"""
import argparse
import os
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402

SR = 32000
BOOT = 10 * SR          # xptrace は台本の前に電源投入から 10 秒走らせる
PROBE_KEY, PROBE_PITCH = 0x6c, 0x3a510
SERV_MARK = '21f67a'    # SERV のタスクはボイスの見回りの 1 巡に 1 回、ここで RAM 0x1004cf8 に書く


PREFIX = []  # 何よりも前に置く台本の行 (例: tools/custom/sc8850_fastcopy.py の progpatch の行)


def timed(lines):
    """'wait n' とほかの行でできた台本の [(サンプル, 行)]。"""
    t, out = 0, []
    for line in lines:
        if line.startswith('wait '):
            t += int(line.split()[1])
        else:
            out.append((t, line))
    return out, t


PROBE_PORT, PROBE_CH = 1, 0   # --probe P,C: 探り音の USB のポート (0-3) とチャンネル (0-15)
FIRST = 0.5                   # --first: 最初の探り音の時刻 (秒、曲の拍に合わせるとき)


def merge(song_lines, every, to=None):
    evs, end = timed(song_lines)
    if (PROBE_PORT, PROBE_CH) != (1, 0) or any(l.startswith(f'midip {PROBE_PORT} ') and
                                               int(l.split()[2], 16) & 0x0f == PROBE_CH for _, l in evs):
        # 曲が探り音のパートを使う: そこでのチャンネルのメッセージを捨て、落ち着いたら Piano 1 (バンク 0) にする
        own = lambda l: l.startswith(f'midip {PROBE_PORT} ') and int(l.split()[2], 16) & 0x0f == PROBE_CH and \
            int(l.split()[2], 16) < 0xf0
        evs = [e for e in evs if not own(e[1])]
        c = PROBE_CH
        evs += [(int(0.4 * SR), f'midip {PROBE_PORT} {0xb0 | c:02x} 00 00'), (int(0.4 * SR), f'midip {PROBE_PORT} {0xb0 | c:02x} 20 00'),
                (int(0.4 * SR), f'midip {PROBE_PORT} {0xc0 | c:02x} 00'), (int(0.4 * SR), f'midip {PROBE_PORT} {0xb0 | c:02x} 07 64')]
    if to:
        end = min(end, int(to * SR))
        evs = [e for e in evs if e[0] <= end]
    probes = []
    t = int(FIRST * SR)
    while t < end:
        probes.append(t)
        evs.append((t, f'midip {PROBE_PORT} {0x90 | PROBE_CH:02x} {PROBE_KEY:02x} 7f'))
        evs.append((t + int(0.1 * SR), f'midip {PROBE_PORT} {0x80 | PROBE_CH:02x} {PROBE_KEY:02x} 00'))
        t += int(every * SR)
    evs.sort(key=lambda e: e[0])
    out, now = ['writes 1'], 0
    for t, line in evs:
        if t > now:
            out.append(f'wait {t - now}')
            now = t
        out.append(line)
    out.append('wait 16000')
    return out, probes


ROMS = None    # --image: そのプログラムの像を入れた ROM のフォルダー (sc8850_bench.emu_roms)


def run(lines, prefix=None):
    tmp = tempfile.mkdtemp()
    tr = os.path.join(tmp, 't')
    p = subprocess.Popen([X.DRIVER, ROMS or X.ROMS, X.WAVE, tr], stdin=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         env=dict(os.environ, XPTRACE_WRITEPC='1004cf8 1004cfa'))
    _, err = p.communicate('\n'.join((PREFIX if prefix is None else prefix) + lines) + '\n')
    serv = np.array([int(x.split()[1]) for x in err.splitlines() if x.startswith('W ') and x.split()[5] == SERV_MARK])
    ons = []
    with open(tr) as f:
        for line in f:
            if line.startswith('#') or line.startswith('S'):
                continue
            p_ = line.split()
            if p_[2] == '1200' and p_[4] == f'{PROBE_PITCH:x}':
                ons.append(int(p_[0]))
    os.remove(tr)
    return np.array(ons), serv


def report(probes, ons, serv):
    probes = np.array(probes) + BOOT
    lat = []
    for t in probes:
        i = np.searchsorted(ons, t)
        lat.append((ons[i] - t) if i < len(ons) else np.nan)
    lat = np.array(lat, float) / SR * 1000
    ok = lat[~np.isnan(lat)]
    if not len(ok):
        print(f'probes {len(lat)}, answered 0')
        return lat
    print(f'probes {len(lat)}, answered {len(ok)}; latency ms: median {np.median(ok):.1f}, 90% {np.percentile(ok, 90):.1f}, '
          f'99% {np.percentile(ok, 99):.1f}, max {ok.max():.1f}')
    d = np.diff(serv[serv > BOOT]) / SR * 1000
    print(f'SERV passes {len(d) + 1}: interval ms median {np.median(d):.1f}, 90% {np.percentile(d, 90):.1f}, max {d.max():.1f}')
    worst = np.argsort(-np.nan_to_num(lat, nan=1e9))[:10]
    for k in sorted(worst):
        print(f'  probe at {(probes[k] - BOOT) / SR:7.2f} s: {lat[k]:6.1f} ms')
    return lat


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('smf', nargs='?')
    ap.add_argument('--every', type=float, default=0.25)
    ap.add_argument('--to', type=float)
    ap.add_argument('--idle', type=float)
    ap.add_argument('--patch', help='先頭に置く xptrace の台本の行のファイル (progpatch ...)')
    ap.add_argument('--image', help='純正の代わりに使うプログラムの像 (改造のビルドなど)')
    ap.add_argument('--first', type=float, default=0.5, help='最初の探り音の時刻 (秒)')
    ap.add_argument('--probe', help='P,C: 探り音のパート (USB のポート 0-3、チャンネル 0-15。既定 1,0 = B01)')
    a = ap.parse_args()
    FIRST = a.first
    if a.probe:
        PROBE_PORT, PROBE_CH = (int(x) for x in a.probe.split(','))
    if a.image:
        import sc8850_bench as B
        ROMS = B.emu_roms(a.image)
    if a.patch:
        PREFIX[:] = open(a.patch).read().splitlines()
    song = [f'wait {int(a.idle * SR)}'] if a.idle else S.script(a.smf, tail=0.5).lines[1:]
    lines, probes = merge(song, a.every, a.to)
    report(probes, *run(lines))
