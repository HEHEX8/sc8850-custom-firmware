#!/usr/bin/env python3
"""演奏画面のメーターの 1 回分 0x293cd2 を 1 つのループに書き直す (2026-12-19、Build 0169、開発版)。

ユーザー: 「293cd2 を詰める」。調べ: local/analysis/other_tasks/README.md。
0x293cd2 は MAIN のメーターの時刻ごとに、表示しているポートの 16 パートについて
  レベル = 棒の表 0x28056c[ 0x204e90(パートの表 0x28054c[パート & 15] | ポート, 0) >> 8 ] (符号つきバイト)
  ピーク (0x105fba8) の保持と落下 (保持の数え 0x105fc28)、設定の読み出し 0x2b5300 (202 と 322)、
  前に描いた値 (0x105fb28) と違うか、ピークが動いたときだけ棒を描く 0x29411e
をする。元はコンパイラーが 4 パートずつ展開した形で、値をスタックに出し入れしている (デモの 40〜50 秒で MAIN の 73 ms)。
4 つ組の 1 つ目 (k % 4 == 0) だけピークの保持が 20・落下が −4、ほかは 10・−8 (元のまま写す)。

書き直し: 1 つのループで、パートの番号・数え・今のレベルを r8〜r13 に置く。呼ぶ関数 (0x2b5300、0x204e90、0x29411e) と
呼ぶ順・引数、表に書く値と順は元と同じ。
    外すとき: MODS_NO_METERLOOP=1
"""
import hashlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ENTRY, END = 0x293cd2, 0x294110                 # 元の関数 (定数の置き場を含む)
BODY_SHA = '4bfc4b465eb787d5'                    # 0x293cd2-0x294110 の sha256 の頭 (ほかの改造を当てた後の形。dispfast が読み出しの定数を 0x2b5300 に替えている)
LITS = dict(getter=0x293dd8, level=0x293de0, parttab=0x293ddc, bar=0x293de4, last=0x293dcc, hold=0x293dd0, peak=0x293dd4)
EXPECT = dict(parttab=0x28054c, bar=0x28056c, last=0x105fb28, hold=0x105fc28, peak=0x105fba8)
DRAW = 0x29411e
ORG, LIMIT = 0x2d5800, 0x2d5a00      # 空きフラッシュ (levelfast 0x2d5680〜0x2d5800 の後ろ、notefix 0x2d6000 の前)

CODE = """
; r8 = k (0〜15)、r9 = 設定の読み出し、r10 = パートの番号、r11 = 保持の数えの表、r12 = 前に描いた値の表、r13 = 今のレベル、r14 = ピークの表
; @(0,r15) = ポート (パートの番号の上位、0x00 / 0x10 / 0x20 / 0x30)、@(4,r15) = ピークが動いた印
meter:  mov.l   r14,@-r15
        mov.l   r13,@-r15
        mov.l   r12,@-r15
        mov.l   r11,@-r15
        mov.l   r10,@-r15
        mov.l   r9,@-r15
        mov.l   r8,@-r15
        sts.l   pr,@-r15
        add     #-8,r15
        mov.l   #0x{getter:x},r9
        mov.w   #900,r4
        jsr     @r9
        mov     #-1,r5
        mov.w   #0xf0,r1
        and     r1,r0
        mov.l   r0,@r15             ; ポート
        mov     r0,r10              ; 最初のパート
        mov     #0,r8
        mov.l   #0x{hold:x},r11
        mov.l   #0x{last:x},r12
        mov.l   #0x{peak:x},r14
part:   mov     r10,r0
        and     #15,r0
        add     r0,r0
        mov.l   #0x{parttab:x},r1
        mov.w   @(r0,r1),r4
        mov.l   @r15,r0
        or      r0,r4
        mov.l   #0x{level:x},r1
        jsr     @r1                 ; レベル (r4 = パート、r5 = 0)
        mov     #0,r5
        exts.w  r0,r0
        shlr8   r0                  ; (0〜0x7fff なので元の算術ずらしと同じ)
        mov.l   #0x{bar:x},r1
        mov.b   @(r0,r1),r13        ; 今のレベル (符号つき)
        mov     #0,r0
        mov.l   r0,@(4,r15)         ; 印 = 0
        mov     r10,r0
        add     r0,r0               ; r0 = パート x 2
        mov.w   @(r0,r14),r2        ; ピーク
        cmp/ge  r13,r2
        bt      pnot
        mov.w   r13,@(r0,r14)       ; ピークを上げる
        mov     r0,r3
        mov     r8,r0
        tst     #3,r0
        mov     r3,r0
        bt/s    hold20
        mov     #20,r3
        mov     #10,r3
hold20: mov.w   r3,@(r0,r11)
        mov     #1,r3
        bra     after
        mov.l   r3,@(4,r15)
pnot:   cmp/pl  r2
        bf      after
        mov.w   @(r0,r11),r3
        add     #-1,r3
        mov.w   r3,@(r0,r11)
        exts.w  r3,r3
        cmp/pl  r3
        bt      after
        mov     r0,r3
        mov     r8,r0
        tst     #3,r0
        mov     r3,r0
        bt/s    fall4
        add     #-4,r2
        add     #-4,r2              ; 4 つ組の 2〜4 つ目は −8
fall4:  mov.w   r2,@(r0,r14)
        mov     #1,r3
        mov.l   r3,@(4,r15)
        exts.w  r2,r2
        cmp/pz  r2
        bt      after
        mov     #0,r3
        mov.w   r3,@(r0,r14)
after:  mov.w   #202,r4
        jsr     @r9
        mov     r10,r5
        tst     r0,r0
        bt      off
        mov.w   #322,r4
        jsr     @r9
        mov     r10,r5
        tst     r0,r0
        bf      on
off:    mov     r10,r4
        mov     #-1,r5
        mov.l   #0x{draw:x},r1
        jsr     @r1
        mov     #0,r6
        mov     r10,r0
        add     r0,r0
        mov     #-1,r3
        mov.w   r3,@(r0,r12)
        mov     #0,r3
        mov.w   r3,@(r0,r14)
        bra     next
        mov.w   r3,@(r0,r11)
on:     mov     r10,r0
        add     r0,r0
        mov.w   @(r0,r12),r3
        cmp/eq  r13,r3
        bf      draw
        mov.l   @(4,r15),r3
        tst     r3,r3
        bt      next
draw:   mov     r10,r4
        mov     r13,r5
        mov.w   @(r0,r14),r6
        mov.l   #0x{draw:x},r1
        jsr     @r1
        nop
        mov     r10,r0
        add     r0,r0
        mov.w   r13,@(r0,r12)
next:   add     #1,r10
        add     #1,r8
        mov     #16,r3
        cmp/ge  r3,r8
        bt      done
        bra     part
        nop
done:   add     #8,r15
        lds.l   @r15+,pr
        mov.l   @r15+,r8
        mov.l   @r15+,r9
        mov.l   @r15+,r10
        mov.l   @r15+,r11
        mov.l   @r15+,r12
        mov.l   @r15+,r13
        rts
        mov.l   @r15+,r14
        .pool
"""


def image_patches(img):
    rd = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
    sha = hashlib.sha256(img[ENTRY - BASE:END - BASE]).hexdigest()[:16]
    assert sha == BODY_SHA, f'meter fn {sha}'
    v = {k: rd(a) for k, a in LITS.items()}
    for k, e in EXPECT.items():
        assert v[k] == e, (k, hex(v[k]))
    assert all(b == 0xff for b in img[ORG - BASE:LIMIT - BASE]), 'not free'
    code, _ = SA.assemble(ORG, CODE.format(draw=DRAW, **v))
    assert ORG + len(code) <= LIMIT, hex(ORG + len(code))
    # 0x293cd2: mov.l @(定数),r0 / jmp @r0 / nop / 定数 (0x293cd8)。引数はない
    hook = bytes.fromhex('d001402b0009') + ORG.to_bytes(4, 'big')
    return [(ORG - BASE, code), (ENTRY - BASE, hook)]


if __name__ == '__main__':
    img = open(sys.argv[1], 'rb').read()
    print(hashlib.sha256(img[ENTRY - BASE:END - BASE]).hexdigest()[:16])
