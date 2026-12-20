#!/usr/bin/env python3
"""バグ #38 (第 91 回) の修正: EFX を切り替えると、新しいプログラムが前のエフェクトの残した LSP のリングの上で始まる。

EFX の切り替えは段の表 0x226e20 を通る (0x270144 の 1 刻みに 1 段): 1 は枠組みの出力の語を消音し、3 はプログラム 1
(純正の ERAM を消すプログラム: 切り替えの間に ERAM は 0 になる。実機でも同じ) を読み、5
(0x2701f8) はタイプのプログラムとパラメーターを読み (0x270470 -> ローダー 0x271088)、6 は消音を解く。リング
(LSP のホスト 0x00-0x7f) はどこも書かない: 新しいプログラムは前のエフェクト (とプログラム 1) の升の値から始まる。
切り替えでの破裂音や、前に何を鳴らしたかしだいで固まった DC・リミットサイクル (limit cycle) が出る (第 89-90 回)。

段 5 の表の項目を stub へ向ける: LSP を止め (config 0x1001、純正の 0x2712b0)、リングの 128 語に 0 を書き
(ホストのポートへ純正の 0x2711f8 と同じ形で書く。語ごとに割り込みを止める)、純正の段 5 を走らせ (止めている間にプログラムと
パラメーターを書く)、また動かし (config 0x0001)、段 5 の結果を返す。このとき出力はまだ消音中
(段 6 が 3 刻み後に消音を解く)。

ビルドには入れない (第 91 回): エミュではどの切り替えでもリングが書かれるのが見えるが、音は変わらない。65 タイプすべて
-> Distortion で、ありとなしの出力が同じ (Build 0057 と純正の像)。切り替えの 2 秒後のリングも
前に何を鳴らしても同じ (プログラムが読むものを上書きするか、入力なしで同じ値に落ち着く)。
ERAM は純正の段 3 (プログラム 1、実機で確かめた) が既に消している。#38 の記録として残す。

    local/venv/bin/python tools/custom/sc8850_ringclear.py            (パッチを xptrace の progpatch の行で出す)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
STUB = 0x2d7000                              # 空いたプログラムのフラッシュ (notefix 0x2d6000-、xgbridge 0x2d8000-)
STEP5_ENTRY, STEP5 = 0x226e20 + 5 * 4, 0x2701f8
LSP_CONFIG = 0x2712b0                        # r4 = 設定の語 (0x1001 で止める、0x0001 で動かす)

SRC = """
step5:  sts.l   pr,@-r15
        mov.l   #LSP_CONFIG,r1
        mov.w   #0x1001,r4
        jsr     @r1
        nop
        mov.l   #0x5c0000,r6        ; LSP のホストのポート
        mov     #0,r5               ; リングのアドレス
        mov.w   #0x80,r3
rz_l:   mov.w   #4000,r7            ; 準備よし: +3 のビット 0 が 0 (回数に上限あり)
rz_w:   mov.b   @(3,r6),r0
        tst     #1,r0
        bt      rz_go
        dt      r7
        bf      rz_w
rz_go:  stc     sr,r2
        mov     r2,r0
        or      #0xf0,r0
        ldc     r0,sr
        mov     #0,r0
        mov.b   r0,@(4,r6)
        mov.b   r0,@(3,r6)
        mov.b   r0,@(2,r6)
        mov.b   r0,@(1,r6)
        mov     r5,r0
        mov.b   r0,@(0,r6)          ; アドレスの下のバイトで確定する
        ldc     r2,sr
        add     #1,r5
        cmp/hs  r3,r5
        bf      rz_l
        mov.l   #STEP5,r1           ; 純正の段 5: タイプのプログラムとパラメーター
        jsr     @r1
        nop
        mov.l   r0,@-r15
        mov.l   #LSP_CONFIG,r1
        jsr     @r1
        mov     #1,r4
        mov.l   @r15+,r0
        lds.l   @r15+,pr
        rts
        nop
"""


def stub():
    return SA.assemble(STUB, SRC.replace('LSP_CONFIG', hex(LSP_CONFIG)).replace('#STEP5', '#' + hex(STEP5)))


def image_patches(img=None):
    code, labels = stub()
    if img is not None:
        assert img[STEP5_ENTRY - BASE:STEP5_ENTRY - BASE + 4] == STEP5.to_bytes(4, 'big'), '段の表が変わっている'
        assert all(b == 0xff for b in img[STUB - BASE:STUB - BASE + len(code)]), 'stub の置き場が空いていない'
    return [(STUB - BASE, code), (STEP5_ENTRY - BASE, labels['step5'].to_bytes(4, 'big'))]


if __name__ == '__main__':
    for off, data in image_patches():
        print(f'progpatch {BASE + off:x} ' + ' '.join(f'{b:02x}' for b in data))
