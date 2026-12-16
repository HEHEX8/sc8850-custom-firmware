#!/usr/bin/env python3
"""SC-88Pro (制御 ROM SC-GS A '96、H8/510 10 MHz) のエミュで、和音 (同じチャンネルに N 音) のノート・オンの仕事を数える。
local/xptrace/protrace.cpp を使う。波形 ROM は 0 (CPU の仕事だけを見る)。

    local/venv/bin/python local/analysis/xp6_noteon_cost/run88pro.py N free|steal [--din] [--out FILE]
      free : ほかに鳴っている音なし / steal: ほかの 14 パートが Strings を 5 音ずつ伸ばしてボイス (64) を埋めた上で
      --din: DIN の速さで 1 通ずつ渡す (1 通 3 バイト = 0.96 ms)。なければ届いた通をすぐ次々に渡す (CPU の処理だけ)
"""
import argparse, collections, os, subprocess, tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')
DRIVER = os.path.join(ROOT, 'local', 'gearmulator', 'temp', 'b88', 'source', 'ronaldo', '88emu', 'protrace')
ROM = os.path.join(ROOT, 'local', 'rom', 'sc88pro', 'sc88pro_control.bin')
HZ = 10_000_000


def script(n, mode, din, prog=0):
    s = ['wait 192000', 'midi f0 41 10 42 12 40 00 7f 00 41 f7', 'wait 32000']
    chans = [c for c in range(16) if c != 9]
    for c in chans:
        s += [f'midi {0xb0 | c:02x} 00 00', f'midi {0xc0 | c:02x} {prog if c == 0 else 48:02x}']
    s.append('wait 16000')
    if mode == 'steal':
        for i, c in enumerate(chans[1:]):
            for k in range(5):
                s.append(f'midi {0x90 | c:02x} {40 + 3 * k + i % 7:02x} 50')
        s.append('wait 48000')
    s += [f'pacing {1 if din else 0}', 'log 1', 'mark burst']
    s += [f'midi 90 {36 + k:02x} 64' for k in range(n)]
    s += ['wait 64000', 'log 0']
    return s


def xpstates(ev, lo, hi, gap=40):
    """XP への読み書きが gap ステート以内で続く区間の長さの和 (= H8 が XP に読み書きする列にいた時間のおおよそ)"""
    ts = [int(p[1]) for p in ev if p[0] == 'B' and lo <= int(p[1]) <= hi]
    return sum(b - a for a, b in zip(ts, ts[1:]) if b - a <= gap)


def analyse(path, n):
    ev = [l.split() for l in open(path)]
    t0 = next(int(p[1]) for p in ev if p[0] == '#')
    dl = [int(p[1]) for p in ev if p[0] == 'D' and int(p[1]) >= t0]
    # キー・オン: 0x0000 (波形の制御) を書いたあとの 0x3900〜0x3906 の書き込みの組
    keyon, armed, last = [], False, None
    for p in ev:
        if p[0] != 'X':
            continue
        if p[2] == '0000':
            armed = True
        elif p[2] == '3900' and armed:
            keyon.append(int(p[1]))
            armed = False
    keyon = keyon
    tl = keyon[-1]
    first = dl[0]
    c = collections.Counter()
    for p in ev:
        if p[0] != 'B':
            continue
        t = int(p[1])
        if not first <= t <= tl + 40:
            continue
        o = int(p[2], 16) & 0x3fff
        k = 'マスク' if 0x3900 <= o < 0x3908 else 'ボイス' if o < 0x3000 or 0x3a00 <= o < 0x3c00 else f'ほか{o & 0x3f00:04x}'
        c[(k, p[4])] += 1
    z = next((int(p[2]) for p in ev if p[0] == 'Z'), 0)
    lat = [(k - d) / HZ * 1000 for k, d in zip(keyon, dl)]
    return dict(n=n, last_ms=(tl - first) / HZ * 1000, per_ms=(tl - first) / HZ * 1000 / n, keyon=len(keyon),
                acc=dict(c), lat=lat, asleep=z, xpstates=xpstates(ev, first, tl))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('n', type=int)
    ap.add_argument('mode', choices=['free', 'steal'])
    ap.add_argument('--din', action='store_true')
    ap.add_argument('--out')
    ap.add_argument('--prog', type=int, default=0, help='和音のパートの音色 (既定 0 = Piano 1、1 パーシャル)')
    a = ap.parse_args()
    out = a.out or os.path.join(tempfile.mkdtemp(), 't')
    subprocess.run([DRIVER, ROM, out], input='\n'.join(script(a.n, a.mode, a.din, a.prog)) + '\n', text=True, check=True)
    r = analyse(out, a.n)
    print(f"{a.mode}{' DIN' if a.din else ''} N={a.n}: 最初に渡してから最後のキー・オンまで {r['last_ms']:.2f} ms "
          f"(1 音 {r['per_ms']:.3f} ms)、キー・オン {r['keyon']}")
    print(f"  XP の読み書きの列にいたステート (間 40 以下を足す) {r['xpstates']} = {r['xpstates'] / HZ * 1000:.2f} ms "
          f"({r['xpstates'] / HZ * 1000 / r['last_ms'] * 100:.1f} %)")
    print('  XP へのバス (バイト単位、w / r): ' + '  '.join(f'{k[0]} {k[1]} {v}' for k, v in sorted(r['acc'].items())))
    if a.din:
        print('  1 音ずつの遅れ (渡した時刻 → キー・オン) ms: ' + ' '.join(f'{x:.2f}' for x in r['lat']))


if __name__ == '__main__':
    main()
