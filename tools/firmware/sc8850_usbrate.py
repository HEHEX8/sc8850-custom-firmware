#!/usr/bin/env python3
"""USB-MIDI のパケット 1 つにかかる SH の手間 (第 63 回)。USB のポート A へ、間隔をそろえた流れ (表示の SysEx 22 00 00 にデータ 120 バイト =
1 メッセージ 44 パケット、F8 のクロック、または 3 バイトの CC) を RATE パケット/秒で SECONDS 秒送り、標本を取る (xptrace 'profile 1')。
同じ長さの何もしない走りより多く忙しかった時間をパケット数で割ったものが、パケットあたりの手間 (USB0 の割り込み + USB のタスク +
SCRX + MIDI の解釈 + メッセージがすること)。流した走りの重い関数も出す。

    local/venv/bin/python tools/firmware/sc8850_usbrate.py ROMDIR [--kind sysex|f8|cc] [--rate 2000] [--seconds 1]
                                                              [--patch LINES.txt] [--top 25] [--sat]

--sat: 間隔をそろえる代わりに、実機で測った上限で 4 秒ぶんのパケットを一度に待ち行列へ入れ、SH が取り終えるまでの時間を
出す (たまった分がはけた = 忙しい区間の終わり)。つまりエミュのパケット/秒の上限。
エミュのステートは 28.224 MHz の SH のステート。実機は約 1.2 倍遅い (docs/実機検証キュー.md)。
"""
import argparse
import collections
import os
import sys

ap = argparse.ArgumentParser()
ap.add_argument('roms')
ap.add_argument('--kind', default='sysex', choices=['sysex', 'f8', 'cc'])
ap.add_argument('--rate', type=float, default=2000)
ap.add_argument('--seconds', type=float, default=1.0)
ap.add_argument('--patch')
ap.add_argument('--top', type=int, default=25)
ap.add_argument('--period', type=int, default=53)
ap.add_argument('--quiet', action='store_true')
ap.add_argument('--burst', type=int, default=1, help='この数ずつまとめてメッセージを続けざまに送る (速さは平均で保つ)')
a = ap.parse_args()
os.environ['SC8850_ROMS'] = os.path.abspath(a.roms)

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_load as LD  # noqa: E402

SR = 32000
STATES_PER_S = 28.224e6


def sysex(k):
    data = [(k * 7 + i) & 0x3f for i in range(120)]
    body = [0x22, 0x00, 0x00] + data
    s = (-sum(body)) & 0x7f
    return [0xf0, 0x41, 0x10, 0x45, 0x12] + body + [s, 0xf7]


def message(k):
    if a.kind == 'sysex':
        return sysex(k), 44
    if a.kind == 'f8':
        return [0xf8], 1
    return [0xb0 | (k & 15), 0x10 + (k >> 4 & 15), k & 0x7f], 1


def stream(rate, seconds):
    """xptrace の行: `rate` パケット/秒で出るように間隔をそろえたメッセージ。(lines, packets) を返す。"""
    lines, t, k, sent = [], 0.0, 0, 0
    end = seconds * SR
    while True:
        msg, n = message(k)
        at = (sent - sent % (a.burst * n)) / rate * SR
        if at >= end:
            break
        w = int(at) - int(t)
        if w > 0:
            lines.append(f'wait {w}')
            t += w
        lines.append('midip 0 ' + ' '.join(f'{b:02x}' for b in msg))
        sent += n
        k += 1
    if end - t > 0:
        lines.append(f'wait {int(end - t)}')
    return lines, sent


def measure(lines):
    hist, perms, _ = LD.run(lines, period=a.period)
    return hist, sum(b for _, b, _ in perms), sum(t for _, _, t in perms)


if a.patch:
    LD.PREFIX[:] = [l for l in open(a.patch).read().splitlines() if l.strip()]
settle = ['wait 32000']
LD.PREFIX[:] = LD.PREFIX + settle
idle_hist, idle_busy, idle_n = measure([f'wait {int(a.seconds * SR)}'])
lines, packets = stream(a.rate, a.seconds)
hist, busy, n = measure(lines)
extra = (busy - idle_busy * n / idle_n) * a.period
per = extra / packets
print(f'{a.kind}: {a.seconds:g} 秒で {packets} パケット ({a.rate:g}/秒)。忙しさ {100 * busy / n:.1f} % (何もしないとき {100 * idle_busy / idle_n:.1f} %)')
print(f'パケットあたり: {per:.0f} ステート = エミュで {per / STATES_PER_S * 1e6:.1f} us、実機で {1.2 * per / STATES_PER_S * 1e6:.1f} us (x1.2)。'
      f'何もしないときの負荷を含めた上限 エミュ {(1 - idle_busy / idle_n) * STATES_PER_S / per:.0f} /秒、'
      f'実機 {(1 - idle_busy / idle_n) * STATES_PER_S / per / 1.2:.0f} /秒')
T22 = [('USB0', 0x107f000, 0x107f200), ('ASGN', 0x107f200, 0x107f400), ('SCRX', 0x107f400, 0x107f600),
       ('PRON', 0xfffff88c, 0xfffffa40), ('SERV', 0xfffffa40, 0xfffffbf4), ('PLAY', 0x1050000, 0x10503fc),
       ('DISP', 0x10503fc, 0x10507fc), ('MAIN', 0x10507fc, 0x1050bfc), ('POLL', 0x1050bfc, 0x1050ffc),
       ('EFCT', 0x1050ffc, 0x10513fc), ('idle', 0x10513fc, 0x10517fc)]
T22 += [(n, lo, hi) for n, _, lo, hi in LD.TASKS if n in ('USB0', 'ASGN', 'SCRX')]   # 純正のスタックの置き場


def task(sp, lvl):
    for nm, lo, hi in T22:
        if lo < sp <= hi:
            return nm + ('/irq' if lvl else '')
    return f'sp{sp >> 8:x}'


if not a.quiet:
    tk = collections.Counter()
    for pc, pr, lvl, c, sp in hist:
        tk[task(sp, lvl)] += c
    print('スタック (タスク) と割り込みの段ごとのステート / パケット (何もしない走りの仕事を含む): ' +
          ', '.join(f'{k} {v * a.period / packets:.0f}' for k, v in tk.most_common(12)))
    ilo, ihi = LD.TASKS[-1][2], LD.TASKS[-1][3]

    def per_func(h, scale=1.0):
        out = collections.Counter()
        for pc, pr, lvl, c, sp in h:
            if not (lvl == 0 and ilo < sp <= ihi):
                out[(LD.func_of(pc), lvl > 0)] += c * scale
        return out
    delta = per_func(hist)
    delta.subtract(per_func(idle_hist, n / idle_n))
    print(f'{"func":>8} {"states/pkt":>10}  (流した走り − 何もしない走り。* = 割り込みの段)')
    for (f, irq), c in sorted(delta.items(), key=lambda kv: -kv[1])[:a.top]:
        print(f'{LD.name(f):>8}{"*" if irq else " "} {c * a.period / packets:9.0f}')
