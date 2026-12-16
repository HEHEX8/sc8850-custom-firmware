#!/usr/bin/env python3
"""A 160 x 64 image as the SC-8850's stock full-screen bitmap SysEx (no firmware change needed), for trying a start-up
image on the hardware.

Stock handler (program ROM 0x20d09c / 0x20cf4a): Roland model ID 0x45 (display), DT1 to address 20 0n 00, n = 0..15,
108 data bytes each = 1728 bytes = 64 rows x 27 bytes, 6 pixels per byte (bit 5 = leftmost, 1 = dark; the last 2 of the
162 columns are off screen). 0x21f084 copies page n into the display buffer; page 15 raises the "show" flag, and the
image then covers the whole screen for a few seconds before the play screen returns (emulator: shown 0.2-1.2 s after the
last page, gone at 5 s). Other addresses of model 0x45: 10 00 00 = text in the title line, 10 01 00 = 16 x 16 dots in
the meter frame (SC-55 style).

    local/venv/bin/python tools/custom/sc8850_bitmap_sysex.py IMAGE.png OUT.mid [--invert] [--repeat SECONDS] [--dev 10]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_splash as SP  # noqa: E402
from sc8850_debug_entry import smf  # noqa: E402

ROWS, ROW_BYTES, PAGES, PAGE_BYTES = 64, 27, 16, 108


def pack(img):
    """img: (64, 160) bool, True = dark -> 1728 bytes."""
    out = []
    for y in range(ROWS):
        for b in range(ROW_BYTES):
            v = 0
            for i in range(6):
                x = b * 6 + i
                if x < img.shape[1] and img[y, x]:
                    v |= 0x20 >> i
            out.append(v)
    return out


def messages(img, dev=0x10):
    buf = pack(img)
    out = []
    for n in range(PAGES):
        body = [0x20, n, 0x00] + buf[n * PAGE_BYTES:(n + 1) * PAGE_BYTES]
        out.append(bytes([0xF0, 0x41, dev, 0x45, 0x12] + body + [(128 - sum(body) % 128) % 128, 0xF7]))
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('out')
    ap.add_argument('--invert', action='store_true')
    ap.add_argument('--repeat', type=float, default=0, help='send again every N seconds for 30 s (keeps it on screen)')
    ap.add_argument('--dev', type=lambda s: int(s, 16), default=0x10)
    a = ap.parse_args()
    msgs = messages(SP.load(a.image, a.invert), a.dev)
    ev, t = [], 0.5
    for rep in range(int(30 / a.repeat) if a.repeat else 1):
        for m in msgs:
            ev.append((t, m)); t += 0.04
        t += a.repeat - 0.04 * len(msgs) if a.repeat else 0
    ev.append((t + 6.0, bytes([0xB0, 0x07, 100])))          # the last event marks the end
    open(a.out, 'wb').write(smf(ev, 'SC-8850 bitmap: ' + os.path.basename(a.image)))
    print(a.out, len(msgs), 'messages of', len(msgs[0]), 'bytes')
