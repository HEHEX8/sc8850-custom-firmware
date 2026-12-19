#!/usr/bin/env python3
"""パートのメーターのレベル 0x204e90 を詰めた形に (2026-12-19、Build 0168、開発版)。

ユーザー: 「では SERV 以外のものを今度は詰める」「続けて」。調べ: local/analysis/other_tasks/README.md。
0x204e90 (r4 = パート 0〜15、r5 = ポート 0〜3) は演奏画面のメーター 0x293cd2 などから 1 パートずつ呼ばれ、
パートの声の連なり (パートの表 *(0x1000598) の関数の値 + (パート + 16 x ポート) x 1104、+596 から節、節の +0 が声、節の +16 が次の節、
声の +260 が次の声) をたどって、(声 +172 >> 2) x (声 +156 >> 2) (mul.l の下位 32 ビット) の最大を求め、>> 15 を返す
(0x3fffffff 以上があれば 0x7fff)。たどる間は RTOS の切り替えを止める (0x2ab0 で止め、0x2b38 で戻す。戻すときに切り替えの見直し)。
デモの 40〜50 秒で MAIN の 110〜120 ms (MAIN の 2 割)。

変えたこと
  - 声のないパート (+596 が 0) は、鍵をかけずにすぐ 0 を返す (元は鍵をかけて外すだけ。1 語の読みなので鍵は要らない)。
    声のあるパートは元と同じく鍵をかけ、鍵の後で連なりの頭を読み直す。
  - 声のループは声 +156 を指す番地で回し、+172 は @(16)、次の声 +260 は @(r0 = 104) で読む。定数はレジスターに置き、
    フラッシュの定数の読みをループから外す (1 声 19 命令 + 定数 2 つ → 14 命令)。
  - 積むのは pr と (声があるときだけ) MACL。表の底の関数と鍵の関数が r0〜r3 しか使わないので、r4〜r7 で用を足す。
    パートの番地の掛け算 (x 1104) はずらしと足し算で。返す値・MACL を保つこと・r8〜r15 を保つことは元と同じ。
    外すとき: MODS_NO_LEVELFAST=1
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ENTRY = 0x204e90
ENTRY_ORIG = bytes.fromhex('2fe66053d23c2fd64f224f12')       # 0x204e90-0x204e9c
ORG, LIMIT = 0x2d5680, 0x2d5800      # 空きフラッシュ (lcdfast 0x2d5600〜0x2d5680 の後ろ、notefix 0x2d6000 の前)

CODE = """
; 表の底の関数 *(0x1000598) (内蔵 RAM の g47cc、純正 0x2047cc) は r0〜r3、鍵の 0x2ab0 は r0〜r2、0x2b38 は r0〜r2 だけを使う
; (0x2b38 から切り替えが起きても、r2〜r7 はタスクの情報に積まれて戻る)。r4〜r7 で用を足し、積むのは pr と (声があるときだけ) MACL
level:  sts.l   pr,@-r15
        mov.l   #0x1000598,r1
        mov.l   @r1,r1
        jsr     @r1                 ; パートの表の底 (r4 / r5 は元と同じく渡す)
        mov     r5,r0               ; (元と同じく r0 = r5)
        exts.w  r5,r5
        shll2   r5
        shll2   r5
        exts.w  r4,r4
        add     r4,r5               ; x = パート + 16 x ポート
        shll2   r5
        shll2   r5                  ; 16x
        mov     r5,r1
        shll2   r5                  ; 64x
        add     r5,r1               ; 80x
        shll2   r5
        shll2   r5                  ; 1024x
        add     r1,r5               ; 1104x (元の muls.w / mul.l と同じ下位 32 ビット)
        add     r0,r5               ; r5 = パートの番地
        mov.w   #596,r0
        mov.l   @(r0,r5),r6
        tst     r6,r6
        bf      busy
        lds.l   @r15+,pr            ; (rts は遅延枠より前の pr で戻るので、取り出してから)
        rts
        mov     #0,r0               ; 声のないパートは鍵をかけずに 0
busy:   sts.l   macl,@-r15
        mov.l   #0x2ab0,r1          ; 切り替えを止める (元と同じ)
        jsr     @r1
        mov     #0,r7               ; r7 = 最大
        mov.w   #596,r0
        mov.l   @(r0,r5),r6         ; 鍵の後で頭を読み直す
        mov.l   #0x3fffffff,r2
        mov.w   #156,r1
        tst     r6,r6
        bt/s    lend
        mov     #104,r0
ln:     mov.l   @r6,r4
        tst     r4,r4
        bt      lnext
        add     r1,r4               ; r4 = 声 + 156
lv:     mov.l   @r4,r5              ; +156
        mov.l   @(16,r4),r3         ; +172
        shlr2   r5
        mov.l   @(r0,r4),r4         ; 次の声 (+260)
        shlr2   r3
        mul.l   r5,r3
        sts     macl,r5
        cmp/hs  r2,r5
        bt      lsat
        cmp/hs  r5,r7
        bt      lv2
        mov     r5,r7
lv2:    tst     r4,r4
        bf/s    lv
        add     r1,r4
lnext:  mov.l   @(16,r6),r6
        tst     r6,r6
        bf      ln
lend:   mov.l   #0x2b38,r1          ; 切り替えを戻す (元と同じ)
        jsr     @r1
        nop
        mov     r7,r0
        shlr8   r0
        shlr2   r0
        shlr2   r0
        shlr2   r0
        shlr    r0
lret:   lds.l   @r15+,macl
        lds.l   @r15+,pr
        rts
        nop
lsat:   mov.l   #0x2b38,r1
        jsr     @r1
        nop
        mov.w   #0x7fff,r0
        bra     lret
        nop
        .pool
"""


def image_patches(img):
    assert img[ENTRY - BASE:ENTRY - BASE + len(ENTRY_ORIG)] == ENTRY_ORIG, 'level fn'
    assert all(b == 0xff for b in img[ORG - BASE:LIMIT - BASE]), 'not free'
    code, _ = SA.assemble(ORG, CODE)
    assert ORG + len(code) <= LIMIT, hex(ORG + len(code))
    # 0x204e90: mov.l @(定数),r0 / jmp @r0 / nop / nop / 定数 (0x204e98)。r0 は引数でない
    hook = bytes.fromhex('d001402b00090009') + ORG.to_bytes(4, 'big')
    return [(ORG - BASE, code), (ENTRY - BASE, hook)]


if __name__ == '__main__':
    img = open(sys.argv[1], 'rb').read()
    for o, d in image_patches(img):
        print(f'{BASE + o:06x} {len(d)} {d.hex()}')
