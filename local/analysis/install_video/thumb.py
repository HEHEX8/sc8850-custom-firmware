#!/usr/bin/python3
"""導入の動画のサムネイル (1280x720、YouTube 用)。2026-12-16。

    /usr/bin/python3 local/analysis/install_video/thumb.py WORK OUT.png

目玉は USB のクラス準拠 (標準 USB-MIDI) 化: 左に大きく見出し、右に改造版の起動画面 (エミュの液晶、オレンジ)、下の帯に改造で変わること。
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

WORK, OUT = sys.argv[1], sys.argv[2]
W, H = 1280, 720
HIRA = '/System/Library/Fonts/ヒラギノ角ゴシック W%d.ttc'
ON, OFF = (52, 22, 8), (255, 150, 52)
ORANGE = (255, 168, 70)
ACCENT = (79, 214, 227)


def font(w, s):
    return ImageFont.truetype(HIRA % w, s)


def lcd(path, scale):
    L = open(path).read().split('\n')
    w, h = map(int, L[1].split())
    im = Image.new('RGB', (w, h), OFF)
    px = im.load()
    for y, row in enumerate(L[2:2 + h]):
        for x, c in enumerate(row[:w]):
            if c == '1':
                px[x, y] = ON
    return im.resize((w * scale, h * scale), Image.NEAREST)


def glow(img, box, radius, color, blur):
    g = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(g).rounded_rectangle(box, radius=radius, fill=color)
    g = g.filter(ImageFilter.GaussianBlur(blur))
    img.paste(g, (0, 0), g)


def outlined(d, xy, s, f, fill, stroke=6, anchor='la'):
    d.text(xy, s, font=f, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=(8, 9, 12))


def main():
    img = Image.new('RGB', (W, H), (16, 17, 22))
    glow(img, [700, 60, 1280, 460], 60, (255, 120, 20, 70), 80)
    # 右: 改造版の起動画面 (160x64 → 3 倍)
    splash = lcd(os.path.join(WORK, 'emu/boot/070.pbm'), 3)
    x, y = 752, 150
    glow(img, [x - 24, y - 24, x + splash.width + 24, y + splash.height + 24], 24, (255, 140, 40, 150), 22)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([x - 12, y - 12, x + splash.width + 12, y + splash.height + 12], radius=12, fill=(8, 8, 10))
    img.paste(splash, (x, y))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([x - 12, y + splash.height + 34, x + splash.width + 12, y + splash.height + 96], radius=14, fill=ACCENT)
    d.text((x + splash.width / 2, y + splash.height + 65), '純正から導入する手順', font=font(9, 36), fill=(8, 18, 28), anchor='mm')
    # 左: 題と見出し
    outlined(d, (44, 40), 'SC-8850 カスタム・ファームウェア G0007', font(8, 34), (235, 237, 240), stroke=4)
    outlined(d, (36, 112), 'USB', font(9, 150), (255, 255, 255), stroke=8)
    outlined(d, (40, 270), 'ドライバー', font(9, 104), ORANGE, stroke=8)
    outlined(d, (40, 392), '不要', font(9, 104), ORANGE, stroke=8)
    outlined(d, (40 + font(9, 104).getlength('不要') + 14, 418), 'に', font(9, 80), (255, 255, 255), stroke=7)
    # 下の帯
    d.rectangle([0, 540, W, H], fill=(8, 9, 12))
    d.text((W / 2, 584), 'Windows 11・Apple シリコン Mac でも USB でつながる', font=font(8, 40), fill=(255, 255, 255), anchor='mm')
    chips = ['標準 USB-MIDI (クラス準拠)', '不具合を修正', 'XG を MU1000 寄りに', '発音の遅れを短縮']
    f = font(7, 25)
    gap = 12
    widths = [f.getlength(c) + 36 for c in chips]
    cx = (W - sum(widths) - gap * (len(chips) - 1)) / 2
    for i, (c, w) in enumerate(zip(chips, widths)):
        d.rounded_rectangle([cx, 628, cx + w, 680], radius=26, outline=ORANGE, width=3,
                            fill=(255, 168, 70) if i == 0 else (30, 22, 14))
        d.text((cx + w / 2, 654), c, font=f, fill=(20, 12, 4) if i == 0 else (255, 236, 214), anchor='mm')
        cx += w + gap
    d.text((W - 20, H - 10), '非公式の改造 / 液晶はエミュレーター', font=font(4, 16), fill=(120, 125, 135), anchor='rb')
    img.save(OUT)
    print(OUT, img.size)


if __name__ == '__main__':
    main()
