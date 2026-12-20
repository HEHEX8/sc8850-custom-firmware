#!/usr/bin/env python3
"""演奏画面の更新を軽くする。20 Hz のメーターの更新 0x293cd2 は、表示する 16 パートごとに、パラメーター 202 (40 1x 08 の辺り、
パートの旗) と 322 (40 4x 19) を検査付きのパラメーターの読み取り 0x296d0a (値 0x296d52 + 範囲 0x297ce4 + エラーの窓の検査) で読む。
1 秒に 640 回の検査付きの読み取りで、tools/custom/sc8850_fastparam.py の後でも 1 回約 1,500 ステート。パートのメーターを
出すかを決めるためだけに使う。

どちらもパートの構造体のただの欄 (基点 *(0x1052850)、パートごとに 0x450、GS のブロックの順: 16 ごとの SubNum n は
n < 9 でパート n+1、n = 9 で 0、n >= 10 で n に当たる):
  202 = バイト +0x39e のビット 1 (0 / 1)      322 = バイト +0x417
ALL 画面 (PART< と PART> を同時に。16-A / 32-AB / 32-CD / 64PART) も 0x287e24 で最大 64 パートについて同じことをする:
検査付きの読み取りが 128 回、1 回の更新で約 14 ms かかり、液晶は 1 秒に約 5 回しか変わらなかった。
どちらの更新も呼ぶ関数ポインター (R9、定数 0x293dd8 と 0x287f10 = 0x296d0a) を stub へ向け、この 2 つは直接返し、
ほかのパラメーター (900、今のパート) はすべて 0x296d0a へ渡す。322 のバイトが 0x80 以上 (0-127 の範囲の外、実際には
起きない) のときも 0x296d0a へ渡すので、内部エラーの検査は変わらない。

    local/venv/bin/python tools/custom/sc8850_dispfast.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
STUB = 0x2b5300
PART_MAP = 0x2b53c0             # 16 バイト: SubNum % 16 -> ブロックの中のパートの構造体の番号
LITERALS, ORIGINAL = (0x293dd8, 0x287f10), 0x296d0a   # 演奏画面 0x293cd2、ALL 画面 (16 / 32 / 64 パート) 0x287e24
PART_BASE_PTR = 0x1052850
PID_FLAG, PID_BYTE = 202, 322
OFF_FLAG, OFF_BYTE = 0x39e, 0x417


def stub():
    a = Asm(STUB)
    a.lit(1, PID_FLAG)
    a.w += [0x3410]                         # cmp/eq r1,r4
    a.br(0x89, 'p202')
    a.lit(1, PID_BYTE)
    a.w += [0x3410]
    a.br(0x89, 'p322')
    a.label('orig')
    a.lit(1, ORIGINAL)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop

    def part_ptr():                         # r2 = SubNum r5 のパートの構造体
        a.w += [0x6053, 0xc90f]             # mov r5,r0 ; and #15,r0
        a.lit(1, PART_MAP)
        a.w += [0x001c,                     # mov.b @(r0,r1),r0
                0x6253, 0xe1f0, 0x2219,     # mov r5,r2 ; mov #-16,r1 ; and r1,r2
                0x302c,                     # add r2,r0           (番号)
                0x6103, 0x4108, 0x4108,     # mov r0,r1 ; shll2 r1 ; shll2 r1      (x16)
                0x6213, 0x4208,             # mov r1,r2 ; shll2 r2                 (x64)
                0x6323, 0x4308, 0x4308,     # mov r2,r3 ; shll2 r3 ; shll2 r3      (x1024)
                0x321c, 0x323c]             # add r1,r2 ; add r3,r2                (x1104 = 0x450)
        a.lit(1, PART_BASE_PTR)
        a.w += [0x6112, 0x321c]             # mov.l @r1,r1 ; add r1,r2
    a.label('p202')
    part_ptr()
    a.lit(0, OFF_FLAG)
    a.w += [0x002c, 0x4001, 0xc901,         # mov.b @(r0,r2),r0 ; shlr r0 ; and #1,r0
            0x000b, 0x0009]                 # rts ; nop
    a.label('p322')
    part_ptr()
    a.lit(0, OFF_BYTE)
    a.w += [0x002c, 0xc880]                 # mov.b @(r0,r2),r0 ; tst #0x80,r0
    a.br(0x8b, 'orig')                      # bf orig (>= 0x80: 検査付きの読み取りへ)
    a.w += [0x000b, 0x600c]                 # rts ; extu.b r0,r0
    return a.finish()


def image_patches():
    code = stub()
    assert STUB + len(code) <= PART_MAP
    pm = bytes([1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 10, 11, 12, 13, 14, 15])
    return [(STUB - BASE, code), (PART_MAP - BASE, pm)] + [(lit - BASE, STUB.to_bytes(4, 'big')) for lit in LITERALS]


def script_lines():
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches()]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
