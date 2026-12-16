#!/usr/bin/env python3
"""SC-8850 wave ROM: descrambled image (local/rom/stock/sc8850_wave.bin, the two XP dump-layout
chips R01891445 + R01891456 run through gearmulator's decodeXpWaveDump) and the FCE-DPCM decoder.

Sample table entry (tools/rom/sc8850_rom.py Rom.sample): b0 = chip select << 4 | bank, then a 3-byte
address; loop and end likewise (addresses within the same chip/bank). Each 1 MiB bank holds its
own exponent table: the 16-bit word at (addr & ~0x3f) >> 5 carries four 4-bit exponents, one per
16 bytes (nibble (addr >> 4) & 3). A byte is a signed mantissa; delta = mantissa << exponent
(exponents 11-15: zero), summed into an 18-bit wrapping accumulator.
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_rom import Rom  # noqa: E402

WAVE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'local', 'rom', 'stock', 'sc8850_wave.bin')
_img = None


def image():
    global _img
    if _img is None:
        _img = np.fromfile(WAVE, np.uint8)
    return _img


def bank_base(b0):
    return ((b0 >> 4) & 7) * 0x400000 + (b0 & 0x0F) * 0x100000


def decode(b0, start, end):
    """Accumulator values (int, 18-bit signed) for addresses start..end inclusive."""
    img = image()
    base = bank_base(b0)
    a = np.arange(start, end + 1, dtype=np.int64) & 0xFFFFF
    m = img[base + a].view(np.int8).astype(np.int64)
    w = (a & ~0x3F) >> 5
    ex = img[base + w].astype(np.int64) | (img[base + w + 1].astype(np.int64) << 8)
    e = (ex >> (((a >> 4) & 3) * 4)) & 0xF
    d = np.where(e <= 10, m << np.minimum(e, 10), 0)
    acc = np.cumsum(d) & 0x3FFFF
    return np.where(acc >= 0x20000, acc - 0x40000, acc)


def sample(rom, n):
    """The ROM sample n as float (-1..1) plus its loop start index, via the sample table."""
    s = rom.sample(n)
    raw = rom.d[rom.samples_at + n * 22]
    x = decode(raw, s['start'] & 0xFFFFFF, s['end'] & 0xFFFFFF)
    return x / 131072.0, (s['loop'] - s['start']) & 0xFFFFFF, s


def deltas(b0, start, end):
    """The per-address deltas (int) for addresses start..end."""
    acc = decode(b0, start, end)
    return np.diff(np.r_[0, acc])


def loop_points(rom, n):
    """(mode, L, E) of sample n: loop mode (record byte 10), loop start and end relative to the
    sample start."""
    s = rom.sample(n)
    return (rom.d[rom.samples_at + n * 22 + 10], (s['loop'] - s['start']) & 0xffffff,
            (s['end'] - s['start']) & 0xffffff)


def loops(rom, n):
    """Whether the XP keeps playing sample n while the note sounds: a forward loop (mode 0) with
    0 < L < E, or any alternating one (mode 1, 0 <= L < E; L = 0 ping-pongs the whole sample)."""
    mode, L, E = loop_points(rom, n)
    return (mode == 0 and 0 < L < E) or (mode == 1 and 0 <= L < E)


def playable(rom, n):
    """A sample as the XP plays it, for a player that only loops forward: (data float, loop
    (start, end) or None). Loop mode (record byte 10): 0 forward loop, 1 alternating, 2 one-shot,
    6 reverse one-shot (read from the end towards the start).

    Alternating (xpLib advanceVoiceAddress): the voice runs from the sample start to E; at a loop
    boundary it flips direction without moving, so the boundary address is fetched twice: 0..E,
    then E..L, L..E, E..L, ... The DPCM accumulator (18 bits, wrapping) adds every fetched delta
    whichever way the address runs, so the backward pass is the forward one mirrored and negated.
    The deltas of L..E sum to 0 for every alternating sample in the ROM (acc[E] == acc[L-1]), so
    after E..L the accumulator stands where it stood before L in the first pass: the fetch sequence
    from L on repeats L..E, E..L exactly, and the data 0..E, E..L loops seamlessly over [L, end)
    (a nonzero sum would be spread over the loop as a ramp). L = 0, the loop start at the sample
    start, ping-pongs the whole sample: it is not a one-shot."""
    rec = rom.d[rom.samples_at + n * 22:rom.samples_at + n * 22 + 22]
    s = rom.sample(n)
    b0, mode = rec[0], rec[10]
    st, lp, en = s['start'] & 0xffffff, s['loop'] & 0xffffff, s['end'] & 0xffffff
    if mode == 6:
        dl = deltas(b0, st, en)
        y = np.cumsum(dl[::-1])
        return y / 131072.0, None
    acc = decode(b0, st, en)
    L, E = lp - st, en - st
    if mode == 1 and 0 <= L < E:
        dl = np.diff(np.r_[0, acc]).astype(np.int64)
        y = np.cumsum(dl[np.r_[np.arange(0, E + 1), np.arange(E, L - 1, -1)]])
        drift = int(y[-1] - (y[L - 1] if L else 0))   # the backward pass's end vs the value before L
        y = (((y + 0x20000) & 0x3FFFF) - 0x20000).astype(float)
        if drift % 0x40000:
            y[L:] -= drift * np.arange(1, len(y) - L + 1) / (len(y) - L)
        ls = L
        if ls < 8:          # a SoundFont loop starts 8 points into the sample: rotate it, same sequence
            y = np.r_[y, y[ls:8]]
            ls = 8
        return y / 131072.0, (ls, len(y))
    x = acc / 131072.0
    if mode == 0 and 0 < L < E:
        return x, (L, E + 1)
    return x, None
