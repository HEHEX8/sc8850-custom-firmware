#!/usr/bin/env python3
"""Extracts every picture in the SC-8850 ROMs as PNG.

    python3 tools/rom/sc8850_images.py local/rom/unpacked/images

- Program ROM R01678145: the LCD image catalog at 0x4eb98-0x503f0 (779 entries of 8 bytes: width, height,
  0, 0, bus address) and the images it points to, packed back to back at 0x3fde0-0x4eb97 (rows of
  ceil(width / 8) bytes, bit 7 = left, 1 = dot on). The catalog index is the image number the firmware uses;
  the three fonts (8 x 11, 6 x 7, 6 x 8) are runs of it.
- Internal boot ROM R01783490: the "SOUND Canvas" power-on logo at 0x11b4 (160 x 64, 20 bytes a row,
  each byte bit-reversed before it goes to the SED1335, so bit 0 = left).

Writes one PNG per image at the LCD's own size (black dots on white), sheets per group scaled up with the
catalog numbers, and index.json. The ROM stores 118 of the 779 as byte-identical copies at their own addresses
(mostly instrument icons shared by variations); index.json marks each with same_as = the first one.
"""
import argparse
import json
import os
import struct
import sys
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402

CATALOG = 0x4eb98
CATALOG_END = 0x503f0
LOGO = 0x11b4

# runs of the catalog: (first, last, name, first character code for fonts)
GROUPS = [
    (0, 95, 'font_8x11', 0x20),
    (96, 96, 'misc', None),
    (97, 209, 'font_6x7', 0x10),
    (210, 333, 'font_6x8', None),
    (334, 636, 'inst_40x32', None),
    (637, 778, 'misc', None),
]


def write_png(path, rows, scale=1, on=0, off=255):
    """rows: list of lists of 0/1 (1 = dot on)."""
    h, w = len(rows), len(rows[0])
    raw = b''.join(b'\0' + bytes(on if v else off for v in row for _ in range(scale))
                   for row in rows for _ in range(scale))

    def ch(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w * scale, h * scale, 8, 0, 0, 0, 0)) +
                ch(b'IDAT', zlib.compress(raw, 9)) + ch(b'IEND', b''))


def bitmap(data, off, w, h, msb_left=True):
    bpr = (w + 7) // 8
    rows = []
    for y in range(h):
        row = data[off + y * bpr: off + (y + 1) * bpr]
        bits = []
        for b in row:
            bits += [(b >> (7 - i if msb_left else i)) & 1 for i in range(8)]
        rows.append(bits[:w])
    return rows


# 3 x 5 digits for the sheet labels
DIGITS = ['111101101101111', '010110010010111', '111001111100111', '111001111001111', '101101111001001',
          '111100111001111', '111100111101111', '111001001001001', '111101111101111', '111101111001111']


def label(n):
    s = str(n)
    rows = [[0] * (4 * len(s)) for _ in range(5)]
    for k, c in enumerate(s):
        g = DIGITS[int(c)]
        for y in range(5):
            for x in range(3):
                rows[y][4 * k + x] = int(g[3 * y + x])
    return rows


def sheet(items, cols):
    """items: (number, rows). Cells sized to the largest image, number above each, grey grid between cells."""
    cw = max(max(len(r[0]) for _, r in items), 4 * len(str(items[-1][0])))
    chh = max(len(r) for _, r in items)
    cellw, cellh = cw + 2, chh + 9
    nrows = (len(items) + cols - 1) // cols
    W, H = cols * cellw + 1, nrows * cellh + 1
    px = [[0] * W for _ in range(H)]          # 0 = white, 1 = black, 2 = grid
    for x in range(W):
        for y in range(0, H, cellh):
            px[y][x] = 2
    for y in range(H):
        for x in range(0, W, cellw):
            px[y][x] = 2
    for k, (n, rows) in enumerate(items):
        ox, oy = (k % cols) * cellw + 1, (k // cols) * cellh + 1
        for y, r in enumerate(label(n)):
            for x, v in enumerate(r):
                if v:
                    px[oy + 1 + y][ox + 1 + x] = 2
        for y, r in enumerate(rows):
            for x, v in enumerate(r):
                px[oy + 8 + y][ox + 1 + x] = v
    return px


def write_sheet(path, px, scale=4):
    lv = (255, 0, 170)
    raw = b''.join(b'\0' + bytes(lv[v] for v in row for _ in range(scale)) for row in px for _ in range(scale))
    h, w = len(px), len(px[0])

    def ch(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    with open(path, 'wb') as f:
        f.write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', w * scale, h * scale, 8, 0, 0, 0, 0)) +
                ch(b'IDAT', zlib.compress(raw, 9)) + ch(b'IEND', b''))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('out')
    a = ap.parse_args()
    prog = open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    boot = open(os.path.join(paths.ROMS, 'sc8850_boot.bin'), 'rb').read()
    os.makedirs(a.out, exist_ok=True)

    index = {'catalog': f'program ROM 0x{CATALOG:x}-0x{CATALOG_END:x}, 8 bytes per entry: width, height, 0, 0, '
                        'bus address (ROM at 0x200000); rows of ceil(width/8) bytes, bit 7 = left, 1 = dot on',
             'images': []}
    groups = {}
    first_of = {}
    for first, last, name, code0 in GROUPS:
        sub = os.path.join(a.out, name)
        os.makedirs(sub, exist_ok=True)
        for n in range(first, last + 1):
            w, h, z, addr = struct.unpack('>BBHI', prog[CATALOG + 8 * n: CATALOG + 8 * n + 8])
            assert z == 0 and 0x200000 <= addr < 0x300000, n
            rows = bitmap(prog, addr - 0x200000, w, h)
            write_png(os.path.join(sub, f'{n:03d}_{w}x{h}.png'), rows)
            e = {'index': n, 'group': name, 'width': w, 'height': h, 'rom': f'0x{addr - 0x200000:05x}',
                 'file': f'{name}/{n:03d}_{w}x{h}.png'}
            key = (w, h, tuple(map(tuple, rows)))
            if key in first_of:
                e['same_as'] = first_of[key]
            else:
                first_of[key] = n
            if code0 is not None:
                e['char'] = code0 + n - first
            index['images'].append(e)
            groups.setdefault(name, []).append((n, rows))

    rows = bitmap(boot, LOGO, 160, 64, msb_left=False)
    write_png(os.path.join(a.out, 'boot_logo_160x64.png'), rows)
    write_png(os.path.join(a.out, 'boot_logo_160x64_x4.png'), rows, scale=4)
    index['boot_logo'] = {'rom': 'internal boot ROM R01783490', 'offset': f'0x{LOGO:x}', 'width': 160, 'height': 64,
                          'format': '20 bytes a row, bit 0 = left (the firmware bit-reverses each byte)',
                          'file': 'boot_logo_160x64.png'}

    for name, items in groups.items():
        cols = {'font_8x11': 16, 'font_6x7': 16, 'font_6x8': 16, 'inst_40x32': 16}.get(name, 12)
        write_sheet(os.path.join(a.out, f'sheet_{name}.png'), sheet(items, cols))
    json.dump(index, open(os.path.join(a.out, 'index.json'), 'w'), indent=1, ensure_ascii=False)
    print(f'{len(index["images"])} catalog images ({len(first_of)} distinct) + boot logo -> {a.out}')


if __name__ == '__main__':
    main()
