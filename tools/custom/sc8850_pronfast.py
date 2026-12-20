#!/usr/bin/env python3
"""PRON のノート・オンの依頼の扱いから、無駄な写しを除く (ノート・オンの遅れ)。

内蔵 ROM の手順 0x97c0 (待っているノート・オンの依頼ごとにフラッシュ 0x2070c4 から呼ばれる) は、依頼の枠まるごと
0x450 = 1104 B を、割り込みを止めて作業域 0x10006f4 へ写し、その後に依頼のパーシャルの項を
0x98bc / 0x9946 で処理する (最初のボイスの 68 B をバイトの写し 0x840 で 0x10006b0 へ写し、つながった
各ボイスへ渡す。そこでも 0x840)。網羅の仕事と ROM の 9 曲で測ると (tools/firmware/sc8850_workarea.py の
変種、local/analysis/pron_workarea.json): 1104 B のうち ROM が読むのは +0x220 の数の語と +0x268 の
ポインターだけ (どちらも 0x97c0 自身)、書くものはない。0x10006b0 は写し以外では読みも書きもされない。負荷の
下では、1104 B の写しが 2.3 ms のノート・オンのうち 1.0 ms だった (依頼がいくつも溜まる)。

0x97c0-0x9b74 (0x97c0、0x98bc、0x9946、0x99e4、0x9af4 とそのプール。BSR は中に留まる) を空きの
フラッシュへ移し、リテラルを 2 つ替える: 0x780 (1104 B の写し) -> その 2 つの値だけの写し、0x840 (68 B のバイトの写し)
-> 両端が 4 バイト境界なら (ボイスはそう) ROM の展開した入口を通る long の写し、そうでなければ 0x840。フラッシュの
呼び手のリテラル 0x2071b8 は写しを指す。写しはフラッシュから動く (命令の読みが遅く、1 音約 +0.07 ms) が、
写しを省く (待機時に 1 音約 -0.25 ms、負荷の下ではもっと)。

    local/venv/bin/python tools/custom/sc8850_pronfast.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sc8850_servram as SR  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
CLONE = 0x2d1000
COPY2 = 0x2d0f00
COPY68L = 0x2d0f40
BLOCK = (0x97c0, 0x9b74, [(0x97c0, 0x98ac), (0x98bc, 0x99d0), (0x99e4, 0x9ad8), (0x9af4, 0x9b62)])
LIT_COPY1104, LIT_COPY68 = 0x98b8, 0x99dc
CALLER_LITERAL, ORIGINAL = 0x2071b8, 0x97c0
WORK, COUNT_OFF, PTR_OFF = 0x10006f4, 0x220, 0x268


def irom():
    return open(os.path.join(paths.ROMS, 'sc8850_boot.bin'), 'rb').read()


def copy2():
    """0x780(r0 = 1104、r1 = 作業域、r2 = 依頼) の代わり: 数の語とポインターだけ。"""
    a = Asm(COPY2)
    a.lit(0, COUNT_OFF)
    a.w += [0x032d, 0x0135]                 # mov.w @(r0,r2),r3 ; mov.w r3,@(r0,r1)
    a.lit(0, PTR_OFF)
    a.w += [0x032e, 0x0136]                 # mov.l @(r0,r2),r3 ; mov.l r3,@(r0,r1)
    a.w += [0x000b, 0x0009]
    return a.finish()


def copy68_long():
    """0x840(r0 = 68、r1 = dst、r2 = src) の代わり: ROM の 64 B の入口で 16 個の long と、もう 1 個。どちらかの端が
    4 バイト境界でなければバイトの写し。"""
    a = Asm(COPY68L)
    a.w += [0x6313, 0x232b, 0x6033, 0xc803]   # mov r1,r3 ; or r2,r3 ; mov r3,r0 ; tst #3,r0
    a.br(0x8b, 'bytes')
    a.w += [0x4f22]                         # sts.l pr,@-r15
    a.lit(3, 0x796)
    a.w += [0x430b, 0x2f36]                 # jsr @r3 ; push r3 (入口は rts ; pop r3 で終わる)
    a.w += [0xe040, 0x032e, 0x0136]         # mov #64,r0 ; mov.l @(r0,r2),r3 ; mov.l r3,@(r0,r1)
    a.w += [0x4f26, 0x000b, 0x0009]
    a.label('bytes')
    a.lit(3, 0x840)
    a.w += [0x432b, 0xe044]                 # jmp @r3 ; mov #68,r0
    return a.finish()


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rom = irom()
    rd = lambda a, n: int.from_bytes(rom[a:a + n], 'big')
    assert rd(LIT_COPY1104, 4) == 0x780 and rd(LIT_COPY68, 4) == 0x840
    assert int.from_bytes(img[CALLER_LITERAL - BASE:CALLER_LITERAL - BASE + 4], 'big') == ORIGINAL
    clone = SR.relocate(rom, BLOCK, CLONE, {LIT_COPY1104: COPY2, LIT_COPY68: COPY68L}, base=0)
    c2, c68 = copy2(), copy68_long()
    assert COPY2 + len(c2) <= COPY68L and COPY68L + len(c68) <= CLONE
    out = [(COPY2 - BASE, c2), (COPY68L - BASE, c68), (CLONE - BASE, clone), (CALLER_LITERAL - BASE, CLONE.to_bytes(4, 'big'))]
    for off, data in out:
        if 0x2d0000 <= off + BASE < 0x2e0000:
            assert all(b == 0xff for b in img[off:off + len(data)]), hex(off + BASE)
    return out


def script_lines(img=None):
    out = []
    for off, data in image_patches(img):
        for k in range(0, len(data), 64):
            out.append(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
    return out


if __name__ == '__main__':
    print('\n'.join(script_lines()))
