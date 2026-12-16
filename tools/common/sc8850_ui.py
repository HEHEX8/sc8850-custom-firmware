#!/usr/bin/env python3
"""Drive the SC-8850 front panel in the emulator and collect LCD images and MIDI OUT.

    from sc8850_ui import Ui
    u = Ui(); u.press('Shift', 'Edit'); u.shot('menu'); u.press('F4'); u.shot('bulk'); res = u.run(outdir)
"""
import os
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

BTN = {n: i for i, n in enumerate('Edit PartLeft PartRight Drum Variation Instrument Effects Exit Enter Shift Solo '
                                      'Mute Dec Inc F1 F2 F3 F4 InstMap ValuePush PreviewPush'.split())}
BTN |= {'CursorDown': BTN['Variation'], 'CursorUp': BTN['Instrument']}   # VAR. / INST: on the part screen they move the
# cursor to the VAR. / INST field, in lists VAR. is down and INST is up (manual p.159-166; docs/パネル操作.md)
SR = 32000


class Ui:
    def __init__(self, prefix=()):
        self.lines = list(prefix) + ['writes 0']
        self.shots = []

    def wait(self, s):
        self.lines.append(f'wait {int(s * SR)}')

    def press(self, *names, hold=0.1, after=0.3):
        for n in names:
            self.lines.append(f'button {BTN[n]} 1')
            self.wait(0.05)
        self.wait(hold)
        for n in reversed(names):
            self.lines.append(f'button {BTN[n]} 0')
        self.wait(after)

    def encoder(self, d, after=0.2):
        self.lines.append(f'encoder {d}')
        self.wait(after)

    def midi(self, b):
        self.lines.append('midi ' + ' '.join(f'{x:02x}' for x in b))

    def shot(self, name):
        self.shots.append(name)
        self.lines.append(f'lcd @{name}')

    def run(self, outdir, env=None):
        os.makedirs(outdir, exist_ok=True)
        lines = [l.replace('lcd @', f'lcd {outdir}/') + ('.pbm' if l.startswith('lcd @') else '') for l in self.lines]
        lines.append('midiout')
        tr = os.path.join(outdir, 'trace')
        subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True,
                       env=dict(os.environ, **(env or {})))
        if self.shots:
            png([pbm(os.path.join(outdir, n + '.pbm')) for n in self.shots], os.path.join(outdir, 'shots.png'))
        return [l for l in open(tr) if l.startswith(('MO', 'MU'))]


def pbm(path):
    """The LCD image (P1 text, 160 x 64) as a bool array (True = dot on)."""
    t = open(path).read().split('\n')
    w, h = map(int, t[1].split())
    txt = ''.join(t[2:]).replace(' ', '')
    return np.array([c == '1' for c in txt[:w * h]]).reshape(h, w)


def png(imgs, path, scale=3):
    """Images stacked top to bottom into one PNG."""
    import struct
    import zlib
    a = np.concatenate([np.pad(i, ((2, 2), (2, 2)), constant_values=False) for i in imgs], 0)
    a = np.kron(a, np.ones((scale, scale), bool))
    h, w = a.shape
    raw = b''.join(b'\0' + bytes((~a[y]).astype(np.uint8) * 215 + 40) for y in range(h))

    def ch(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 0, 0, 0, 0)) +
                           ch(b'IDAT', zlib.compress(raw)) + ch(b'IEND', b''))


FONT_B = 0x4038a     # program ROM offset of 'B' in the small LCD font (5 x 6 dots, 7 bytes per character, bits 6-2)


def font():
    import paths
    p = open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    glyphs = {}
    for c in range(0x20, 0x80):
        a = FONT_B + (c - 0x42) * 7
        g = tuple((b >> 2) & 0x1f for b in p[a:a + 6])
        glyphs.setdefault(g, chr(c))
    return glyphs


_FONT = None


def ocr_line(img, y0, x0=55, x1=160):
    """Text of one small-font line whose glyph rows are y0..y0+5 (grid: x = 1 + 6k). Inverted (cursor) cells are
    read as normal text and reported in brackets."""
    global _FONT
    if _FONT is None:
        _FONT = font()
    out, inv_run = [], False
    k0 = (x0 - 1 + 5) // 6
    for k in range(k0, (x1 - 1) // 6):
        x = 1 + 6 * k
        cell = img[y0:y0 + 6, x:x + 5]
        if cell.shape != (6, 5):
            break
        inv = img[y0 - 1:y0 + 7, x - 1:x + 6].mean() > 0.6
        if inv:
            cell = ~cell
        g = tuple(int(''.join('1' if v else '0' for v in row), 2) for row in cell)
        ch = _FONT.get(g, '?' if any(g) else ' ')
        if inv != inv_run:
            out.append('[' if inv else ']')
            inv_run = inv
        out.append(ch)
    if inv_run:
        out.append(']')
    return ''.join(out).rstrip()


def ocr_list(img):
    """The four / five list lines of the right-hand panel area."""
    return [ocr_line(img, y) for y in (14, 21, 28, 35, 42)]
