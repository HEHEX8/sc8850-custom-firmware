#!/usr/bin/env python3
"""演奏画面のメーターの棒を 1 回で描く (16 パートの画面のレベルメーター)。

0x29411e(パート R4、レベル R5、ピーク R6) は 1 パートの棒を描く: 升 = (33 - H) / H、H = 語 0x2805ec (1 なら升は
行 15-47)、x = フレームバッファーの行のバイト 8 + (part & 15)、塗りは行 47 から上へ level * 升 / 127 行、ピークの
印は 47 - peak * 升 / 127 の 1 行。元の処理は 32 段の割り算 (内蔵 ROM 0x4a4) を 3 回と、列を書く処理 0x273f22 を
3 回 (33 行を消す、塗る、ピーク) 呼び、どれもフラッシュから走る: 棒 1 本で約 2,000 ステート、1 回の描き直しで最大 16 本、
1 秒に 40 回描き直す。

置き換えは 2 つの高さを 128 項目の表で引き、列の 33 バイトを 1 回で書く: 塗りの中かピークの行なら 0x7c (ドット 1-5)、
ほかは 0。3 回の書きが残すものとちょうど同じ (レベルが負なら、元と同じく消すだけ)。レベルが 127 を超える、
ピークが 0-127 の外、H != 1 のときは元のコードへ行く。R8-R14、MACH、MACL には触らない。液晶の書き換えの印の語 (dirty) は
0x273f22 と同じように立てる。0x29411e の頭の 6 命令は stub への跳びに変える (stub の番地は置き換えた
バイトの中の、4 にそろった 0x294124 に置く)。stub は元へ戻るときのためにその 6 命令を代わりに実行し、0x29412a へ続く。

    local/venv/bin/python tools/custom/sc8850_playmeter.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
ENTRY, CONTINUE = 0x29411e, 0x29412a
ORIG_HEAD = bytes.fromhex('2fe62fd62fc62fb64f224f12')
H_WORD = 0x2805ec
STUB = 0x2b7800
TABLE = 0x2b7900
FB, DIRTY = 0x10549f0, 0x105eeec
TOP, BOTTOM, CELL = 15, 47, 32
FILL = 0x7c


def table():
    return bytes(level * CELL // 127 for level in range(128))


def stub(fast=False):
    """fast (2026-12-19、Build 0167、開発版): 33 行を 1 行ずつ比べて書く代わりに、0 の行・塗る行をそれぞれ比べずに書き、ピークの行を最後に 1 つ書く
    (書き終えた列のバイトは元と同じ。描くのは裏の絵なので、途中の形は見えない)。"""
    a = Asm(STUB)
    a.w += [0x655f, 0x666f]                 # exts.w r5,r5 ; exts.w r6,r6
    a.w += [0xe07f, 0x3507]                 # mov #127,r0 ; cmp/gt r0,r5        level > 127
    a.br(0x89, 'orig')
    a.w += [0x3606]                         # cmp/hi r0,r6                       peak > 127 または < 0
    a.br(0x89, 'orig')
    a.lit(1, H_WORD)
    a.w += [0x6011, 0x8801]                 # mov.w @r1,r0 ; cmp/eq #1,r0
    a.br(0x8b, 'orig')
    a.lit(1, TABLE)
    a.w += [0x6063, 0x001c, 0xe22f, 0x3208]  # r0 = peak ; r0 = px[peak] ; r2 = 47 ; r2 -= r0   ピークの行
    a.w += [0x4511]                         # cmp/pz r5
    a.br(0x8b, 'nofill')
    a.w += [0x6053, 0x001c, 0xe72f, 0x3708]  # r0 = level ; r0 = px[level] ; r7 = 47 - px      塗る最初の行
    a.br(0xa0, 'col')
    a.w += [0x0009]
    a.label('nofill')                       # level < 0: 元の処理は塗りもピークも描かない
    a.w += [0xe730, 0xe230]                 # r7 = 48, r2 = 48: どの行も届かない
    a.label('col')
    a.w += [0x6043, 0xc90f, 0x7008]         # r0 = 8 + (part & 15)
    a.lit(3, FB + TOP * 27)
    if fast:
        a.w += [0x330c, 0x6133]                 # r3 = row 15 byte ; r1 = r3
        a.w += [0x6473, 0x74f1, 0x4415]         # r4 = r7 - 15 (0 の行の数) ; cmp/pl r4
        a.br(0x8b, 'fill')
        a.w += [0xe000]                         # r0 = 0
        a.label('z')
        a.w += [0x2300, 0x4410]                 # mov.b r0,@r3 ; dt r4
        a.br(0x8f, 'z')                         # bf/s z
        a.w += [0x731b]                         # (遅延枠) r3 += 27
        a.label('fill')
        a.w += [0xe430, 0x3478, 0x4415]         # r4 = 48 - r7 (塗る行の数) ; cmp/pl r4
        a.br(0x8b, 'peak')
        a.w += [0xe000 | FILL]
        a.label('f')
        a.w += [0x2300, 0x4410]
        a.br(0x8f, 'f')
        a.w += [0x731b]
        a.label('peak')
        a.w += [0x3273]                         # cmp/ge r7,r2: ピークの行が塗る行の中 (または 48) なら書かない
        a.br(0x89, 'done')
        a.w += [0x6023, 0x70f1, 0x6403, 0x4000, 0x304c, 0x6403, 0x4008, 0x4000, 0x304c]   # r0 = (r2 - 15) * 27 (MACH / MACL は使わない)
        a.w += [0x310c, 0xe000 | FILL, 0x2100]  # mov.b #FILL,@(r1 + r0)
        a.label('done')
        a.lit(1, DIRTY)
        a.w += [0xe001, 0x2101]                 # 液晶の書き換えの印 (dirty)
        a.w += [0x000b, 0x0009]                 # rts ; nop
        a.label('orig')
        a.w += [0x2fe6, 0x2fd6, 0x2fc6, 0x2fb6, 0x4f22, 0x4f12]
        a.lit(0, CONTINUE)
        a.w += [0x402b, 0x0009]
        return a.finish()
    a.w += [0x330c, 0xe40f, 0xe62f]         # r3 = row 15 byte ; r4 = 15 ; r6 = 47
    a.label('row')
    a.w += [0xe000, 0x3473]                 # r0 = 0 ; cmp/ge r7,r4             行 >= 塗る最初の行
    a.br(0x89, 'set')
    a.w += [0x3420]                         # cmp/eq r2,r4                       行 == ピークの行
    a.br(0x8b, 'store')
    a.label('set')
    a.w += [0xe000 | FILL]
    a.label('store')
    a.w += [0x2300, 0x731b, 0x7401, 0x3467]  # mov.b r0,@r3 ; r3 += 27 ; r4 += 1 ; cmp/gt r6,r4
    a.br(0x8b, 'row')
    a.lit(1, DIRTY)
    a.w += [0xe001, 0x2101]                 # 液晶の書き換えの印 (dirty)
    a.w += [0x000b, 0x0009]                 # rts ; nop
    a.label('orig')
    a.w += [0x2fe6, 0x2fd6, 0x2fc6, 0x2fb6, 0x4f22, 0x4f12]   # 置き換えた 6 命令
    a.lit(0, CONTINUE)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    return a.finish()


def image_patches(img=None, fast=False):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    assert rd(ENTRY, 12) == ORIG_HEAD, rd(ENTRY, 12).hex()
    assert int.from_bytes(rd(H_WORD, 2), 'big') == 1
    # mov.l @(1,PC),r1 (literal at 0x294124) ; jmp @r1 ; nop ; <stub address> ; nop
    hook = b''.join(x.to_bytes(2, 'big') for x in (0xd101, 0x412b, 0x0009)) + STUB.to_bytes(4, 'big') + (0x0009).to_bytes(2, 'big')
    assert len(hook) == 12 and (ENTRY + 6) % 4 == 0
    code = stub(fast)
    assert STUB + len(code) <= TABLE
    return [(STUB - BASE, code), (TABLE - BASE, table()), (ENTRY - BASE, hook)]


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
