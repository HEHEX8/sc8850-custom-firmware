#!/usr/bin/env python3
"""SH cost of one USB-MIDI packet (round 63): a paced stream on USB port A (display SysEx 22 00 00 with 120 data bytes =
44 packets a message, F8 clocks, or 3-byte CCs) at RATE packets/s for SECONDS, profiled (xptrace 'profile 1'); the busy
time above an idle run of the same length, divided by the packets, is the per-packet cost (USB0 interrupt + USB task +
SCRX + the MIDI parser + whatever the message does). Also prints the hottest functions of the streamed run.

    local/venv/bin/python tools/firmware/sc8850_usbrate.py ROMDIR [--kind sysex|f8|cc] [--rate 2000] [--seconds 1]
                                                              [--patch LINES.txt] [--top 25] [--sat]

--sat: instead of pacing, put 4 s worth of packets at the hardware's measured ceiling into the queue at once and report how
long the SH needs to take them (backlog drained = the end of the busy stretch), i.e. the emulator's packets/s ceiling.
Emulator states are 28.224 MHz SH states; the module is about 1.2 x slower (docs/実機検証キュー.md).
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
ap.add_argument('--burst', type=int, default=1, help='messages sent back to back in groups of this many (the rate stays the average)')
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
    """xptrace lines: messages paced so that `rate` packets/s go out; returns (lines, packets)."""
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
print(f'{a.kind}: {packets} packets in {a.seconds:g} s ({a.rate:g}/s); busy {100 * busy / n:.1f} % (idle {100 * idle_busy / idle_n:.1f} %)')
print(f'per packet: {per:.0f} states = {per / STATES_PER_S * 1e6:.1f} us emulator, {1.2 * per / STATES_PER_S * 1e6:.1f} us module (x1.2); '
      f'ceiling with the idle load {(1 - idle_busy / idle_n) * STATES_PER_S / per:.0f} /s emulator, '
      f'{(1 - idle_busy / idle_n) * STATES_PER_S / per / 1.2:.0f} /s module')
T22 = [('USB0', 0x107f000, 0x107f200), ('ASGN', 0x107f200, 0x107f400), ('SCRX', 0x107f400, 0x107f600),
       ('PRON', 0xfffff88c, 0xfffffa40), ('SERV', 0xfffffa40, 0xfffffbf4), ('PLAY', 0x1050000, 0x10503fc),
       ('DISP', 0x10503fc, 0x10507fc), ('MAIN', 0x10507fc, 0x1050bfc), ('POLL', 0x1050bfc, 0x1050ffc),
       ('EFCT', 0x1050ffc, 0x10513fc), ('idle', 0x10513fc, 0x10517fc)]
T22 += [(n, lo, hi) for n, _, lo, hi in LD.TASKS if n in ('USB0', 'ASGN', 'SCRX')]   # stock stack places


def task(sp, lvl):
    for nm, lo, hi in T22:
        if lo < sp <= hi:
            return nm + ('/irq' if lvl else '')
    return f'sp{sp >> 8:x}'


if not a.quiet:
    tk = collections.Counter()
    for pc, pr, lvl, c, sp in hist:
        tk[task(sp, lvl)] += c
    print('states / packet by stack (task) and interrupt level (idle-run work included): ' +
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
    print(f'{"func":>8} {"states/pkt":>10}  (streamed minus idle; * = at interrupt level)')
    for (f, irq), c in sorted(delta.items(), key=lambda kv: -kv[1])[:a.top]:
        print(f'{LD.name(f):>8}{"*" if irq else " "} {c * a.period / packets:9.0f}')
