#!/usr/bin/env python3
"""起動の画面を替える: プログラムのファームが、純正のロゴの後に自前の 160 x 64 の絵を出す。

電源投入時の "SOUND Canvas" のロゴは SH7016 の内蔵のマスク ROM が描く (内蔵 ROM の 0x2426 が、0x11b4 の絵
(20 バイト x 64 行、1 バイト 8 点) をプログラムが始まる前に SED1335 へ送る) ので、アップデーターでは変えられない。
ロゴはプログラムの最初の液晶への転送まで残る (エミュではリセットから約 0.45 秒)。

実機ではプログラムの最初の転送は電源投入から約 3.4 秒後 (エミュは 0.45 秒) なので、時間はリセットからでなく
その最初の転送から数える。

プログラムが表示を送るのは 0x274012 からだけ (MAIN、定数 0x2748c0: 起動時に 1 回と、描画が汚れの語 0x105eeec を
立てたとき)。フレームバッファー 0x10549f0 を DMA のバッファー 0x10550b0 (27 バイト x 64 行、1 バイト 6 点、点 r = ビット 7 - r) へ
写し、0x273fde で DMA を始める。代わりの処理は、最初の転送のときの内蔵 ROM のミリ秒の数 *(0xfffff004、リセットから数える) を
T0 (0x105ee98、DEBUG MAIN の数。電源投入時の RAM の用意だけが 0x0000ffff を書き、その隠し画面だけが読む) に控え、
その後 SHOW_MS の間は、フレームバッファーの代わりに起動の絵を送る。描画はいつもどおりフレームバッファーへ続き、MIDI は初めから受ける。
その後はアイドルのタスク (そのループが定数 0x2208cc を通して 0x220ba2 を呼ぶ) が 100 ms の間、汚れの語を立てるので、
画面に変化がなくても、どの画面でも本物の画面が送られる。

    local/venv/bin/python tools/custom/sc8850_splash.py --preview out.png [--image splash.png|.pbm] [--invert]
絵: 160 x 64 (大きいものは左上から切り取る)、PBM (P1 / P4) か PNG (8 ビットのグレー / RGB / RGBA、
またはパレット)。暗い画素が点になる。--image がなければ、ROM の小さな字で仮の文字を描く。
"""
import argparse
import os
import struct
import sys
import zlib

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
FLUSH_STUB = 0x2b5a00
TICK_STUB = 0x2b5b00
IMAGE = 0x2b5c00                # 1728 バイト、DMA のバッファーの並び
FLUSH_LITERAL, ROM_FLUSH = 0x2748c0, 0x274012
IDLE_LITERAL, ROM_IDLE_CALL = 0x2208cc, 0x220ba2   # アイドルのタスクのループ (0x2208b8) がこれを通して 0x220ba2 を呼ぶ
DMA_START = 0x273fde
TICK = 0xfffff004
DIRTY, DMA_PENDING, DMA_STATUS = 0x105eeec, 0x1055770, 0xffff86dc
SEND_BUF = 0x10550b0
SHOW_MS = 1000                  # 起動の絵を出しておく長さ (プログラムの最初の転送から)
T0 = 0x105ee98
T0_UNSET = 0xffff                # 電源投入時の RAM の用意 (0x220c8e) が 0x0000ffff にしておく。最初の転送はリセットから 0.4-3.5 秒後
REDRAW_MS = 100
W, H, ROW = 160, 64, 27
FONT_B = 0x4038a                # 小さな字: 'B'、1 字 7 バイト、ビット 6-2


def flush_stub(show_ms):
    a = Asm(FLUSH_STUB)
    a.lit(1, TICK)
    a.w += [0x6112]                         # mov.l @r1,r1          r1 = ms
    a.lit(2, T0)
    a.w += [0x6322]                         # mov.l @r2,r3
    a.lit(0, T0_UNSET)
    a.w += [0x3300]                         # cmp/eq r0,r3
    a.br(0x8b, 'have')                      # bf have
    a.w += [0x2212, 0x6313]                 # mov.l r1,@r2 ; mov r1,r3     (最初の転送: T0 = ms)
    a.label('have')
    a.w += [0x3138]                         # sub r3,r1             r1 = ms - T0
    a.lit(2, show_ms)
    a.w += [0x3122]                         # cmp/hs r2,r1
    a.br(0x89, 'orig')                      # bt orig
    # 元の処理の本体 (0x274012-0x274064)、写す元を起動の絵にしたもの
    a.lit(3, 0xffffff0f)
    a.w += [0x0002, 0x2039, 0xcb70, 0x400e]  # stc sr,r0 ; and r3,r0 ; or #0x70,r0 ; ldc r0,sr
    a.lit(4, DMA_PENDING)
    a.lit(0, DMA_STATUS)
    a.w += [0x6002, 0xc802]                 # mov.l @r0,r0 ; tst #2,r0
    a.br(0x89, 'busy')                      # bt busy
    a.w += [0xe700, 0x0002, 0x2471, 0x2039, 0x400e]   # mov #0,r7 ; stc sr,r0 ; mov.w r7,@r4 ; and r3,r0 ; ldc r0,sr
    a.w += [0x6473]                         # mov r7,r4
    a.lit(6, IMAGE)
    a.lit(5, SEND_BUF)
    a.lit(7, 0x1b0)
    a.label('copy')
    a.w += [0x7403, 0x6266, 0x3472, 0x2522, 0x7504,   # add #3,r4 ; mov.l @r6+,r2 ; cmp/hs r7,r4 ; mov.l r2,@r5 ; add #4,r5
            0x6266, 0x2522, 0x6266, 0x7504, 0x2522]   # mov.l @r6+,r2 ; mov.l r2,@r5 ; mov.l @r6+,r2 ; add #4,r5 ; mov.l r2,@r5
    a.br(0x8f, 'copy')                      # bf/s copy
    a.w += [0x7504]                         # add #4,r5 (遅延スロット / delay slot)
    a.lit(0, DMA_START)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    a.label('busy')
    a.w += [0xe201, 0x0002, 0x2421, 0x2039, 0x400e,   # mov #1,r2 ; stc sr,r0 ; mov.w r2,@r4 ; and r3,r0 ; ldc r0,sr
            0x000b, 0x0009]                 # rts ; nop
    a.label('orig')
    a.lit(0, ROM_FLUSH)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    return a.finish()


def tick_stub(show_ms, next_fn):
    """アイドルのタスクの呼び出しの前に (R0-R2 は空き): SHOW_MS <= ms - T0 < SHOW_MS + REDRAW_MS の間、汚れの語を立てる。"""
    a = Asm(TICK_STUB)
    a.lit(2, T0)
    a.w += [0x6222]                         # mov.l @r2,r2
    a.lit(0, T0_UNSET)
    a.w += [0x3200]                         # cmp/eq r0,r2
    a.br(0x89, 'next')                      # bt next (まだ転送していない)
    a.lit(1, TICK)
    a.w += [0x6112, 0x3128]                 # mov.l @r1,r1 ; sub r2,r1
    a.lit(2, show_ms)
    a.w += [0x3122]                         # cmp/hs r2,r1
    a.br(0x8b, 'next')                      # bf next (まだ起動の絵を出している)
    a.lit(2, show_ms + REDRAW_MS)
    a.w += [0x3122]                         # cmp/hs r2,r1
    a.br(0x89, 'next')                      # bt next (とうに過ぎた)
    a.lit(1, DIRTY)
    a.w += [0xe201, 0x2121]                 # mov #1,r2 ; mov.w r2,@r1
    a.label('next')
    a.lit(0, next_fn)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    return a.finish()


def to_lcd(img):
    """160 x 64 の真偽 (True = 点) -> 1728 バイトの DMA のバッファーの並び。"""
    out = bytearray(ROW * H)
    for y in range(H):
        for x in range(W):
            if img[y, x]:
                out[y * ROW + x // 6] |= 0x80 >> (x % 6)
    return bytes(out)


def read_pbm(path):
    d = open(path, 'rb').read()
    toks, pos = [], 0
    while len(toks) < 3:
        while d[pos:pos + 1].isspace():
            pos += 1
        if d[pos:pos + 1] == b'#':
            pos = d.index(b'\n', pos)
            continue
        e = pos
        while not d[e:e + 1].isspace():
            e += 1
        toks.append(d[pos:e])
        pos = e
    w, h = int(toks[1]), int(toks[2])
    if toks[0] == b'P4':
        rb = (w + 7) // 8
        bits = np.unpackbits(np.frombuffer(d[pos + 1:pos + 1 + rb * h], np.uint8).reshape(h, rb), axis=1)
        return bits[:, :w].astype(bool)
    vals = [c for c in d[pos:].decode() if c in '01']
    return np.array([v == '1' for v in vals[:w * h]]).reshape(h, w)


def read_png(path):
    d = open(path, 'rb').read()
    assert d[:8] == b'\x89PNG\r\n\x1a\n', 'PNG でない'
    pos, idat, pal, trns = 8, b'', None, None
    while pos < len(d):
        n, t = struct.unpack('>I4s', d[pos:pos + 8])
        c = d[pos + 8:pos + 8 + n]
        if t == b'IHDR':
            w, h, depth, ctype, _, _, inter = struct.unpack('>IIBBBBB', c)
        elif t == b'PLTE':
            pal = np.frombuffer(c, np.uint8).reshape(-1, 3)
        elif t == b'IDAT':
            idat += c
        pos += 12 + n
    assert inter == 0, 'インターレースの PNG'
    ch = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[ctype]
    bpp = max(1, ch * depth // 8)
    stride = (w * ch * depth + 7) // 8
    raw = zlib.decompress(idat)
    rows, prev = [], bytearray(stride)
    for y in range(h):
        f, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a = line[i - bpp] if i >= bpp else 0
            b, c = prev[i], prev[i - bpp] if i >= bpp else 0
            if f == 1:
                line[i] = (line[i] + a) & 0xff
            elif f == 2:
                line[i] = (line[i] + b) & 0xff
            elif f == 3:
                line[i] = (line[i] + (a + b) // 2) & 0xff
            elif f == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                line[i] = (line[i] + (a if pa <= pb and pa <= pc else b if pb <= pc else c)) & 0xff
        rows.append(bytes(line))
        prev = line
    a = np.frombuffer(b''.join(rows), np.uint8).reshape(h, stride)
    if depth < 8:
        a = np.unpackbits(a, axis=1).reshape(h, -1, depth)
        a = (a * (1 << np.arange(depth - 1, -1, -1))).sum(2)[:, :w]
    elif depth == 16:
        a = a.reshape(h, -1)[:, ::2]
    a = a.reshape(h, w, -1) if ctype != 3 and depth >= 8 else a
    if ctype == 3:
        grey = pal[a].mean(2)
    elif ctype == 0:
        grey = a.reshape(h, w) * (255 // ((1 << depth) - 1) if depth < 8 else 1)
    else:
        grey = a[:, :, :3].mean(2) if ctype in (2, 6) else a[:, :, 0]
        if ctype in (4, 6):
            alpha = a[:, :, -1]
            grey = np.where(alpha < 128, 255, grey)
    return np.asarray(grey) < 128


def load(path, invert=False):
    img = read_png(path) if path.lower().endswith('.png') else read_pbm(path)
    out = np.zeros((H, W), bool)
    h, w = min(H, img.shape[0]), min(W, img.shape[1])
    out[:h, :w] = img[:h, :w]
    return ~out if invert else out


def placeholder(lines=(('SC-8850', 3), ('CUSTOM FIRMWARE', 1))):
    """ROM の小さな字 (5 x 6) で書いた文字。行ごとに拡大して中央に置く。"""
    p = open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    img = np.zeros((H, W), bool)
    blocks = [(t, s, 7 * s) for t, s in lines]
    y = (H - sum(b[2] for b in blocks) + 2) // 2
    for text, s, hh in blocks:
        x = (W - 6 * s * len(text) + s) // 2
        for c in text:
            a = FONT_B + (ord(c) - 0x42) * 7
            for r in range(6):
                bits = (p[a + r] >> 2) & 0x1f
                for k in range(5):
                    if bits & (0x10 >> k):
                        img[y + r * s:y + (r + 1) * s, x + k * s:x + (k + 1) * s] = True
            x += 6 * s
        y += hh
    return img


def image_patches(img=None, splash=None, show_ms=SHOW_MS):
    """img: 当て物を載せるプログラムの像 (アイドルの定数は、もう別の差し込みを指していることがある)。"""
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    splash = placeholder() if splash is None else splash
    next_fn = int.from_bytes(img[IDLE_LITERAL - BASE:IDLE_LITERAL - BASE + 4], 'big')
    assert next_fn == ROM_IDLE_CALL or 0x2b4000 <= next_fn < 0x2e0000, hex(next_fn)
    fl, tk = flush_stub(show_ms), tick_stub(show_ms, next_fn)
    assert FLUSH_STUB + len(fl) <= TICK_STUB and TICK_STUB + len(tk) <= IMAGE
    return [(FLUSH_STUB - BASE, fl), (TICK_STUB - BASE, tk), (IMAGE - BASE, to_lcd(splash)),
            (FLUSH_LITERAL - BASE, FLUSH_STUB.to_bytes(4, 'big')), (IDLE_LITERAL - BASE, TICK_STUB.to_bytes(4, 'big'))]


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--image')
    ap.add_argument('--invert', action='store_true')
    ap.add_argument('--preview', help='液晶に出るとおりの起動の絵の PNG')
    a = ap.parse_args()
    s = load(a.image, a.invert) if a.image else placeholder()
    if a.preview:
        from sc8850_ui import png
        png([s], a.preview)
    print(f'{int(s.sum())} 点')
