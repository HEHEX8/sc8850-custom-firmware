#!/usr/bin/env python3
"""Hardware test for bug candidate #16 (round 70): with more than ~6000 MIDI messages a second on USB port A, do port B's
notes wait until the flood ends? (Emulator: none of port B's notes sound during the flood, then all at once about a second
after it; the emulator's USB sub-MCU is only a behavioural model, so the hardware decides.)

SC8850_USB_FLOOD.mid, two tracks with SMF port meta events (SMF Capture Studio and local/bin/smfplay "SC-8850 Part" send them
to Part A / Part B):
  port A (Part A, ch 1): pitch bend messages at 8000 a second from 2.0 to 5.0 s (24,000 messages), part 1 silent;
  port B (Part B, ch 1): a short woodblock note every 0.25 s from 1.0 to 7.0 s (25 notes).

    local/venv/bin/python tools/hwtest/sc8850_hwtest_usbflood.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_usbflood.py measure REC.wav     (each note's delay against the SMF)
"""
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401

DIV, TEMPO = 960, 500000                 # 1920 ticks a second
RATE, FLOOD = 8000, (2.0, 5.0)
NOTES = [1.0 + 0.25 * i for i in range(25)]
GS_RESET = bytes.fromhex('f0 41 10 42 12 40 00 7f 00 41 f7')


def vlq(v):
    out = [v & 0x7f]
    v >>= 7
    while v:
        out.insert(0, 0x80 | (v & 0x7f))
        v >>= 7
    return bytes(out)


def track(events, port, name):
    """events: [(seconds, bytes)] -> MTrk with a name, a port meta event and the events in time order."""
    data = b'\x00\xff\x03' + vlq(len(name)) + name.encode() + b'\x00\xff\x21\x01' + bytes([port])
    last = 0
    for t, m in sorted(events, key=lambda e: e[0]):
        tick = int(round(t * DIV * 1e6 / TEMPO))
        data += vlq(tick - last)
        last = tick
        data += (b'\xf0' + vlq(len(m) - 1) + m[1:]) if m[0] == 0xf0 else m
    data += b'\x00\xff\x2f\x00'
    return b'MTrk' + struct.pack('>I', len(data)) + data


def make(out):
    a = [(0.0, GS_RESET), (0.5, bytes([0xb0, 7, 0]))]                        # part A1: volume 0 (the bends are only load)
    n = int((FLOOD[1] - FLOOD[0]) * RATE)
    for i in range(n):
        v = 0x2000 + int(0x1000 * np.sin(i / 50))
        a.append((FLOOD[0] + i / RATE, bytes([0xe0, v & 0x7f, v >> 7])))
    b = [(0.5, bytes([0xc0, 115])), (0.55, bytes([0xb0, 7, 110]))]            # part B1: Woodblock
    for t in NOTES:
        b += [(t, bytes([0x90, 76, 120])), (t + 0.08, bytes([0x80, 76, 0]))]
    b.append((8.0, bytes([0xb0, 123, 0])))
    tempo = b'\x00\xff\x51\x03' + TEMPO.to_bytes(3, 'big') + b'\x00\xff\x2f\x00'
    smf = b'MThd' + struct.pack('>IHHH', 6, 1, 3, DIV) + b'MTrk' + struct.pack('>I', len(tempo)) + tempo
    smf += track(a, 0, 'port A flood') + track(b, 1, 'port B notes')
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, 'SC8850_USB_FLOOD.mid')
    open(path, 'wb').write(smf)
    print(path, len(smf), 'bytes,', n, 'pitch bends')


def measure(path):
    from sc8850_hwtest_revtime import load_wav
    a, sr = load_wav(path)
    x = np.asarray(a, float)
    x = x.mean(axis=1) if x.ndim > 1 else x
    hop = int(0.002 * sr)
    m = len(x) // hop
    e = 20 * np.log10(np.sqrt((x[:m * hop].reshape(m, hop) ** 2).mean(axis=1)) + 1e-9)
    ons, i = [], 2
    while i < m:
        if e[i] > -60 and e[i] - e[i - 2] > 12:
            ons.append(i * hop / sr)
            i += int(0.1 * sr / hop)
        else:
            i += 1
    if not ons:
        print('no notes found')
        return
    t0 = ons[0] - NOTES[0]                    # the first note (before the flood) sets the time origin
    print(f'{path}: {len(ons)} onsets (expect {len(NOTES)})')
    for k, t in enumerate(NOTES):
        got = [o - t0 for o in ons if abs(o - t0 - t) < 0.2 or (FLOOD[0] <= t <= FLOOD[1] and t - 0.01 < o - t0 < FLOOD[1] + 3)]
        late = (min(got, key=lambda o: abs(o - t)) - t) if got else None
        tag = 'flood' if FLOOD[0] <= t <= FLOOD[1] else ''
        print(f'  note {k + 1:2d} at {t:5.2f} s {tag:5s} -> ' + (f'{late * 1000:+7.1f} ms' if late is not None else 'missing'))
    print('  onsets:', ' '.join(f'{o - t0:.2f}' for o in ons))


if __name__ == '__main__':
    if len(sys.argv) > 2 and sys.argv[1] == 'make':
        make(sys.argv[2])
    elif len(sys.argv) > 2 and sys.argv[1] == 'measure':
        for p in sys.argv[2:]:
            measure(p)
    else:
        print(__doc__)
