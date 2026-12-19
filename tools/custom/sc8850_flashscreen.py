#!/usr/bin/env python3
"""USB の書き換えの画面 (2026-12-19): 書き換え中・完了・失敗の 3 枚を、純正のプログラム ROM のアイコンとフォントで組む。

書き込み部 (sc8850_usbflash.py) は COMMIT を受けると、フラッシュを消す前にこの 3 枚を RAM へ写し、内蔵 ROM の液晶の関数
(0x24c4 で初期化、0x3740 命令 / 0x374c データ) で SED1335 のグラフィックの面 (VRAM 0x1000、1 行 20 バイト、bit 7 が左) へ送る。
液晶は VRAM を自分で出し続けるので、消去・書き込みの間 (フラッシュが読めない間) も画面は残る。進み具合の棒は、ブロックを
1 つ終えるたびに書き込み部が VRAM へ直に描く (BAR_* の枠の中)。

使うアイコン (純正の画像の番号、tools/rom/sc8850_images.py の一覧): 774 工事中、702 QFP の IC、655 DIP の IC、663 親指を立てた人、
656 警告、704 OK、705 NG、636 本体 (40x32)。文字は 8x11 と 6x7 のフォント。

    local/venv/bin/python tools/custom/sc8850_flashscreen.py --preview OUT_DIR     (3 枚を PNG で、4 倍)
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

W, H, ROW = 160, 64, 20
SIZE = ROW * H                          # 1 枚 1280 バイト
ICON = dict(build=774, qfp=702, dip=655, thumb=663, warn=656, ok=704, ng=705, unit=636)
# 進み具合の棒: 中身は x 48〜111 (バイト 6〜13 にそろう)、y 44〜51。枠はその 2 ドット外
BAR_X0, BAR_W, BAR_Y0, BAR_H = 48, 64, 44, 8


def _catalog():
    d = os.path.join(paths.ROOT, 'local', 'rom', 'unpacked', 'images', 'index.json')
    return json.load(open(d))['images']


def _bitmap(rom, e):
    w, h, off = e['width'], e['height'], int(e['rom'], 16)
    bpr = (w + 7) // 8
    return [[(rom[off + y * bpr + x // 8] >> (7 - x % 8)) & 1 for x in range(w)] for y in range(h)]


class Canvas:
    def __init__(self, rom):
        self.rom, self.cat = rom, _catalog()
        self.px = [[0] * W for _ in range(H)]

    def put(self, rows, x0, y0):
        for y, r in enumerate(rows):
            for x, v in enumerate(r):
                if v and 0 <= x0 + x < W and 0 <= y0 + y < H:
                    self.px[y0 + y][x0 + x] = 1

    def icon(self, name, x0, y0):
        self.put(_bitmap(self.rom, self.cat[ICON[name]]), x0, y0)

    def text(self, s, x0, y0, font='font_8x11', center=False):
        glyphs = {e['char']: e for e in self.cat if e['group'] == font}
        w = glyphs[ord('A')]['width']
        if center:
            x0 = (W - w * len(s)) // 2
        for k, c in enumerate(s):
            self.put(_bitmap(self.rom, glyphs[ord(c)]), x0 + k * w, y0)

    def box(self, x0, y0, x1, y1):
        for x in range(x0, x1 + 1):
            self.px[y0][x] = self.px[y1][x] = 1
        for y in range(y0, y1 + 1):
            self.px[y][x0] = self.px[y][x1] = 1

    def lcd(self):
        """VRAM の並び: 1 行 20 バイト、bit 7 が左"""
        out = bytearray()
        for r in self.px:
            for b in range(ROW):
                v = 0
                for i in range(8):
                    v = v << 1 | r[b * 8 + i]
                out.append(v)
        return bytes(out)


def screens(rom):
    """(書き換え中, 完了, 失敗) の VRAM の中身"""
    up = Canvas(rom)
    up.icon('build', 2, 0)
    up.text('USB UPDATE', 40, 3)
    up.text('Do not turn off!', 40, 18, 'font_6x7')
    up.icon('unit', 2, 32)
    up.icon('qfp', 124, 32)
    up.box(BAR_X0 - 2, BAR_Y0 - 2, BAR_X0 + BAR_W + 1, BAR_Y0 + BAR_H + 1)
    ok = Canvas(rom)
    ok.icon('thumb', 6, 0)
    ok.icon('ok', 44, 4)
    ok.icon('qfp', 122, 0)
    ok.text('UPDATE COMPLETE', 0, 36, center=True)
    ok.text('Turn the power off/on', 0, 52, 'font_6x7', center=True)
    ng = Canvas(rom)
    ng.icon('warn', 6, 0)
    ng.icon('ng', 44, 4)
    ng.icon('dip', 122, 0)
    ng.text('UPDATE FAILED', 0, 36, center=True)
    ng.text('Send it again or DIN', 0, 52, 'font_6x7', center=True)
    return up.lcd(), ok.lcd(), ng.lcd()


def dump_screen(rom):
    """ROM の吸い出し中の画面 (VRAM の並び、棒なし)"""
    dp = Canvas(rom)
    dp.icon('build', 2, 0)
    dp.text('ROM DUMP', 40, 3)
    dp.text('Do not turn off!', 40, 18, 'font_6x7')
    dp.icon('unit', 2, 32)
    dp.text('Reading...', 48, 44, 'font_6x7')
    dp.icon('qfp', 124, 32)
    return dp.lcd()


def to_dma(lcd):
    """VRAM の並び (1 行 20 バイト、8 ドット) → 演奏中のファームの液晶の DMA の並び (1 行 27 バイト、6 ドット、bit 7 が左、sc8850_splash.to_lcd)"""
    out = bytearray(27 * H)
    for y in range(H):
        for x in range(W):
            if (lcd[y * ROW + x // 8] >> (7 - x % 8)) & 1:
                out[y * 27 + x // 6] |= 0x80 >> (x % 6)
    return bytes(out)


def write_png(path, lcd, scale=4):
    rows = [[(lcd[y * ROW + x // 8] >> (7 - x % 8)) & 1 for x in range(W)] for y in range(H)]
    raw = b''.join(b'\0' + bytes((40 if v else 200) for v in r for _ in range(scale)) for r in rows for _ in range(scale))

    def ch(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    open(path, 'wb').write(b'\x89PNG\r\n\x1a\n' + ch(b'IHDR', struct.pack('>IIBBBBB', W * scale, H * scale, 8, 0, 0, 0, 0))
                           + ch(b'IDAT', zlib.compress(raw, 9)) + ch(b'IEND', b''))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--preview', required=True)
    a = ap.parse_args()
    rom = open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    os.makedirs(a.preview, exist_ok=True)
    for name, s in zip(('updating', 'complete', 'failed', 'dump'), screens(rom) + (dump_screen(rom),)):
        write_png(os.path.join(a.preview, f'{name}.png'), s)
        print(name, len(s))
