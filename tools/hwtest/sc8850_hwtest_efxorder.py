#!/usr/bin/env python3
"""Hardware test for bug candidates #22, #24 and #25 (insertion EFX parameters whose DSP state depends on the order they are
sent; found by tools/bughunt/sc8850_efx_order_check.py): one SMF, part 1 through the EFX, three sections:

  #22 Stereo Flanger: saw note with Depth 100 then Feedback 24 (Feedback last), then the same after Depth 99 -> 100 is
      sent again. Expected: the second note about 3 dB quieter (the Feedback-derived coefficient is only written by
      the other parameters' handlers).
  #25 FB P.Shifter: saw note right after selecting the type, then after Hi Gain 59 -> 58 (its default). Expected: the
      second note about 2 dB quieter (the image's Hi Gain shelf b1 has the wrong sign until Hi Gain is written).
  (#23 Clean Gt Multi 1 was withdrawn: the word it leaves stale is not in the signal path in chorus mode; lsp_sim gives
      identical impulse responses for both orders.)
  #24 Bass Multi, Cmp / OD / CF off, EQ M Gain -10 dB: saw note, then after OD Amp 0 -> 1, then after EQ M Gain 13 -> 14.
      Expected: the 2 kHz dip about 6 dB shallower in the middle note, back in the last.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_efxorder.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_efxorder.py measure REC.wav [REC2.wav ...]

(#21 needs no recording: send 40 03 06 = 0 then 64 on GTR Multi 1 and see the panel say On while the compressor stays
off.) The measurement finds the first onset and takes every segment from the SMF timing.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_efx_tables import gs  # noqa: E402
from sc8850_hwtest_revtime import load_wav  # noqa: E402

NOTE = 3.0          # sustained notes
HIT_GAP = 1.5


def sx(line):
    return bytes.fromhex(line[5:])


def p(n, v):
    return sx(gs(0x400303 + n, [v]))


def plan():
    """[(time, bytes)] events and [(kind, label, start, length)] segments to measure."""
    ev, seg = [(0.0, GS_RESET)], []
    t = 0.5

    def at(msg, dt=0.05):
        nonlocal t
        ev.append((t, msg))
        t += dt

    def note(key, label, kind='rms', length=NOTE):
        nonlocal t
        t += 0.5
        ev.append((t, bytes([0x90, key, 100])))
        ev.append((t + length, bytes([0x80, key, 0])))
        seg.append((kind, label, t, length))
        t += length + 1.0

    def hits(label, n=3):
        nonlocal t
        t += 0.5
        for k in range(n):
            ev.append((t, bytes.fromhex('90 4c 7f')))
            ev.append((t + 0.05, bytes.fromhex('80 4c 00')))
            seg.append(('tail', f'{label} hit {k + 1}', t, HIT_GAP - 0.1))
            t += HIT_GAP
        t += 0.5
    for m in ('b0 5b 00', 'b0 5d 00', 'b0 5e 00', 'b0 07 64', 'b0 0b 7f'):
        at(bytes.fromhex(m))
    at(sx(gs(0x404122, [1])))                                # part 1 through the EFX
    # 22: Stereo Flanger
    at(bytes.fromhex('c0 51'))                               # Saw Wave
    at(sx(gs(0x400300, [0x01, 0x23])), 0.5)
    at(p(4, 100))
    at(p(5, 24))
    note(0x30, '#22 Feedback sent last')
    at(p(4, 99))
    at(p(4, 100))
    note(0x30, '#22 after Depth re-sent')
    # 24: Bass Multi
    at(bytes.fromhex('c0 51'))
    at(sx(gs(0x400300, [0x04, 0x05])), 0.5)
    for n, v in ((3, 0), (8, 0), (18, 0), (6, 0), (12, 14)):
        at(p(n, v))
    note(0x30, '#24 EQ M Gain -10 dB', 'band')
    at(p(6, 1))
    note(0x30, '#24 after OD Amp sent', 'band')
    at(p(12, 13))
    at(p(12, 14))
    note(0x30, '#24 after EQ M Gain re-sent', 'band')
    # 25: FB P.Shifter right after selection, then after Hi Gain 59 -> 58 (its default) forces the coefficients
    at(sx(gs(0x400300, [0x01, 0x61])), 0.5)
    note(0x30, '#25 FB P.Shifter as selected')
    at(p(17, 59))
    at(p(17, 58))
    note(0x30, '#25 after Hi Gain 59 -> 58')
    return ev, seg


def measure(path):
    a, sr = load_wav(path)
    x = a.mean(axis=1)
    _, seg = plan()
    env = np.abs(x)
    first = int(np.argmax(env > env.max() * 0.05))
    t0 = seg[0][2]
    print(path.split('/')[-1])
    for kind, label, start, length in seg:
        i = first + int((start - t0) * sr)
        s = x[i:i + int(length * sr)]
        if kind == 'rms':
            m = s[int(0.5 * sr):]
            print(f'  {label:32s} level {20 * np.log10(np.sqrt(np.mean(m ** 2)) + 1e-12):6.2f} dB')
        elif kind == 'tail':
            hit = np.sum(s[:int(0.03 * sr)] ** 2)
            tail = np.sum(s[int(0.10 * sr):] ** 2)
            print(f'  {label:32s} tail / hit {10 * np.log10(tail / hit + 1e-12):6.1f} dB')
        else:
            m = s[int(0.5 * sr):]
            f = np.fft.rfftfreq(len(m), 1 / sr)
            P = np.abs(np.fft.rfft(m * np.hanning(len(m)))) ** 2
            band = lambda lo, hi: 10 * np.log10(P[(f >= lo) & (f < hi)].sum() + 1e-20)
            print(f'  {label:32s} 1.4-2.8 kHz minus 140-280 Hz {band(1400, 2800) - band(140, 280):6.2f} dB')


def main():
    if sys.argv[1] == 'make':
        out = sys.argv[2]
        os.makedirs(out, exist_ok=True)
        ev, seg = plan()
        open(os.path.join(out, 'SC8850_EFX_ORDER.mid'), 'wb').write(smf(ev, 'EFX parameter order #22 #24 #25'))
        print(f'{seg[-1][2] + seg[-1][3] + 2:.0f} s')
    else:
        for path in sys.argv[2:]:
            measure(path)


if __name__ == '__main__':
    main()
