#!/usr/bin/env python3
"""Formulas behind the insertion EFX parameter -> coefficient tables (program ROM 0x227f9a-0x22f380,
found in round 13, local/analysis/efx_param_tables.json), checked against the ROM: each row prints
the largest difference between the table and the formula over the values it covers.

    local/venv/bin/python tools/dsp/sc8850_efx_coef.py [PROGRAM.bin]

v is the parameter value 0-127 as the table is indexed (the panel shows coarser steps for some:
HF Damp and the shelving gains take every 8th / one value per dB). fs = 32 kHz (the LSP rate).
Not covered (no closed form found): Phaser Manual 0x22839a (+ byte table 0x22849a; close to a
first-order all-pass coefficient, A/(f+B)+C off by up to 200), Lo-Fi filters 0x228c9a/d1a/d9a
(7-bit), Rotary / Humanizer Accel 0x229f02 (1..10, 12, 16, 32, 64, 128, 255), 3D Azimuth 0x22f0cd,
and the parametric EQ 5-byte records (0x22c7ae.., 0x22dad2..), which are in the LSP's coefficient
encoding.
"""
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402

FS = 32000
BASE = 0x200000


def main():
    p = sys.argv[1] if len(sys.argv) > 1 else os.path.join(paths.ROMS, 'sc8850_program.bin')
    rom = open(p, 'rb').read()

    def words(a, n=128, signed=False):
        return struct.unpack('>%d%s' % (n, 'h' if signed else 'H'), rom[a - BASE:a - BASE + 2 * n])

    def check(name, addr, formula, n=128, signed=False, vals=None):
        t = words(addr, n, signed)
        idx = vals if vals is not None else range(n)
        err = max(abs(t[i] - formula(i)) for i in idx)
        print(f'{addr:06x}  {name:<44s} max diff {err:8.1f}')

    def onepole(f):                      # one-pole low-pass whose -3 dB point is exactly f
        c = 2 - math.cos(2 * math.pi * f / FS)
        return c - math.sqrt(c * c - 1)

    def shelf(fc, high, v, which):       # first-order shelf (bilinear): the corner fc stays, the other end moves by the gain
        g = 10 ** (max(-12, min(12, v - 64)) / 20)
        k0 = math.tan(math.pi * fc / FS)
        kz, kp = (k0, k0 / g) if not high else (k0, k0 * g)
        if g < 1:
            kz, kp = (k0 * g, k0) if not high else (k0 / g, k0)
        z, pl = (1 - kz) / (1 + kz), (1 - kp) / (1 + kp)
        # H(z) = b0 (1 - z z^-1) / (1 - p z^-1), b0 so the far end (DC for high, Nyquist for low) is 0 dB
        b0 = (1 - pl) / (1 - z) if high else (1 + pl) / (1 + z)
        return {0: b0 * 8192, 1: -b0 * z * 32768, 2: pl * 32768}[which]

    check('Rate 0.05-10 Hz: f * 2^25 / fs', 0x227f9a, lambda v: round((0.05 + v * 0.05 if v < 100 else 0) * 2 ** 25 / FS), vals=range(0, 96, 8))
    check('Depth: 25408 (2^(v/127) - 1)', 0x22829a, lambda v: 25408 * (2 ** (v / 127) - 1))
    check('Phase: v * 2 deg (32768 = 360 deg), to 180', 0x22851a, lambda v: min(16384, round(v * 2 * 32768 / 360)))
    hf = [315, 400, 500, 630, 800, 1000, 1250, 1600, 2000, 2500, 3150, 4000, 5000, 6300, 8000]
    check('HF Damp a: -3 dB exact one-pole, Bypass = 0', 0x22871a, lambda v: onepole(hf[v // 8]) * 32768 if v // 8 < 15 else 0)
    check('HF Damp b = 1 - a', 0x22861a, lambda v: (1 - onepole(hf[v // 8])) * 32768 if v // 8 < 15 else 32767)
    for fc, a, nm in ((224.6, 0x22941a, 'Low 200'), (425.1, 0x22971a, 'Low 400')):
        for j, nmj in enumerate(('b0 (Q13)', 'b1', 'pole')):
            check(f'{nm} shelf {nmj}, fc {fc} Hz', a + 0x100 * j, lambda v, j=j, fc=fc: shelf(fc, False, v, j), signed=True)
    for fc, a, nm in ((3967.1, 0x228e1a, 'High 4k'), (8012.1, 0x22911a, 'High 8k')):
        for j, nmj in enumerate(('b0 (Q13)', 'b1', 'pole')):
            check(f'{nm} shelf {nmj}, fc {fc} Hz', a + 0x100 * j, lambda v, j=j, fc=fc: shelf(fc, True, v, j), signed=True)
    check('GTR Multi Delay: 5 ms steps (160 samples)', 0x229c1a, lambda v: max(1, v * 160))
    check('Compressor Sustain: 32767 10^(-3 (127-v)/127)', 0x22c3f0, lambda v: 32767 * 10 ** (-3 * (127 - v) / 127))
    check('Compressor Attack: ~188.5 25^(v/127), steps of 8', 0x22c2f0, lambda v: 188.5 * 25 ** (v / 127))
    check('Limiter Threshold: 32767 10^(-3 v/127) (0..-60 dB)', 0x22c4f0, lambda v: 32767 * 10 ** (-3 * v / 127))
    check('Limiter Release: 32202 64^(-v/127)', 0x22c5f0, lambda v: 32202 * 64 ** (-v / 127))
    check('Auto Wah Manual: 65536 - 32768 25^(-v/127)', 0x22c0f0, lambda v: 65536 - 32768 * 25 ** (-v / 127))
    check('3D Speed: 65536 - f * 2^26 / fs', 0x22f24e, lambda v: 65536 - (0.05 + 0.05 * v if v < 100 else 0) * 2 ** 26 / FS, vals=range(0, 96))
    check('Pitch Coarse -24..+12: 4096 2^(k/12)', 0x22be06, lambda k: 4096 * 2 ** (k / 12), n=37)
    check('Pitch Fine: 16384 2^(c/1200), 1 cent steps', 0x22be50, lambda c: 16384 * 2 ** (c / 1200), n=16)


if __name__ == '__main__':
    main()
