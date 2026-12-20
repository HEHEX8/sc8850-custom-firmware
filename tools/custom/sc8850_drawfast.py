#!/usr/bin/env python3
"""液晶の描画の基本の処理 (primitive) を速くする。フレームバッファー (0x10549f0) は 1 バイトに 6 ドットを詰める (ドットの 1 行が 27 バイト) ので、
ファームが描く点・横線・文字はどれも、まず x を x / 6 と x % 6 に分ける。使うのは内蔵 ROM の
32 段の符号付き割り算 (0x4a4、商) と余り (0x650) の処理で、どちらも約 125 ステート。n 行のメーターの棒は
その 2n 回ぶんかかる。64 パートの ALL 画面の描き直しでは、これが時間の 35 % だった。

描画の処理 (0x273000-0x274000) のリテラルプール / literal pool のうち 0x650 / 0x4a4 を指す欄を、2 つの
小さな処理 (stub) へ向ける。stub は割る数 (R0) が 6 で割られる数 (R1) が 0-255 なら 256 バイトの表から答え、
それ以外は内蔵 ROM の処理へ跳ぶ (レジスターは同じ: R0 が結果、R2 は保つ)。

    local/venv/bin/python tools/custom/sc8850_drawfast.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
MOD_STUB = 0x2b5400
DIV_STUB = 0x2b5440
MOD_TABLE = 0x2b5500            # x % 6 for x = 0..255
DIV_TABLE = 0x2b5600            # x // 6
ROM_MOD, ROM_DIV = 0x650, 0x4a4
REGION = (0x273000, 0x274400)


def stub(org, table, original):
    a = Asm(org)
    a.w += [0x8806]                         # cmp/eq #6,r0
    a.br(0x8b, 'orig')                      # bf orig
    a.w += [0x2f26, 0x6213, 0x4219, 0x2228]  # push r2 ; mov r1,r2 ; shlr8 r2 ; tst r2,r2
    a.br(0x8b, 'orig_pop')                  # bf orig_pop (r1 outside 0-255)
    a.lit(2, table)
    a.w += [0x6013, 0x002c, 0x600c,         # mov r1,r0 ; mov.b @(r0,r2),r0 ; extu.b r0,r0
            0x000b, 0x62f6]                 # rts ; pop r2
    a.label('orig_pop')
    a.w += [0x62f6]                         # pop r2
    a.label('orig')
    a.w += [0x2f26]                         # push r2
    a.lit(2, original)
    a.w += [0x422b, 0x62f6]                 # jmp @r2 ; pop r2 (遅延スロット / delay slot。跳び先はもう取ってある)
    return a.finish()


def literal_slots(img):
    out = []
    for i in range(REGION[0] - BASE, REGION[1] - BASE, 4):
        v = int.from_bytes(img[i:i + 4], 'big')
        if v in (ROM_MOD, ROM_DIV):
            out.append((BASE + i, v))
    return out


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    out = [(MOD_STUB - BASE, stub(MOD_STUB, MOD_TABLE, ROM_MOD)),
           (DIV_STUB - BASE, stub(DIV_STUB, DIV_TABLE, ROM_DIV)),
           (MOD_TABLE - BASE, bytes(x % 6 for x in range(256))),
           (DIV_TABLE - BASE, bytes(x // 6 for x in range(256)))]
    for slot, v in literal_slots(img):
        out.append((slot - BASE, (MOD_STUB if v == ROM_MOD else DIV_STUB).to_bytes(4, 'big')))
    assert MOD_STUB + len(out[0][1]) <= DIV_STUB and DIV_STUB + len(out[1][1]) <= MOD_TABLE
    return out


def script_lines():
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches()]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
