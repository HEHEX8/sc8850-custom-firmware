#!/usr/bin/env python3
"""液晶の裏の絵へ 1 ビットの絵 (文字など) を描く 0x27380c を速くする (2026-12-19、Build 0170、開発版)。

ユーザー: 「他にいろいろあるんならまとめて全部やって」。調べ: local/analysis/other_tasks/README.md。
0x27380c (r4 = x、r5 = y、r6 = 絵の記述 (+0 幅・+1 高さ (符号つきバイト)、+4 絵の番地)、r7 = 1 なら白黒を逆に) は、
裏の絵 0x10549f0 (1 行 27 バイト、1 バイトに 6 点をビット 7〜2) へ、絵 (1 行ごとにバイトにそろえた 1 ビット、上位ビットから) を描く。
各行で
  頭: x % 6 > 0 なら、6 − x % 6 点を読み (幅を超えても読む)、裏の絵のバイトを (バイト & 表 0x23fdd8[x % 6]) | 点 に
  中: 残りが 6 点以上の間、6 点をビット 7〜2 に並べてバイトをそのまま書く (ビット 1〜0 は 0)
  尻: 残りが k > 0 点なら、k 点を上から並べ、(バイト & 表 0x23fdd0[k]) | 点 に
元は 1 点ごとに約 12 命令 (マスクのずらし・バイトの読み直しの確かめ)。デモの 40〜50 秒で MAIN の 43 ms (呼び手は 0x273b48、1 秒に約 50 回)。

書き直し: 絵のバイトを (バイト << 24) | 0x00800000 (番兵) の形で持ち、1 点を shll (T = 点) と rotcl (出力へ) で送る。
番兵だけが残った (0x80000000) ら次のバイトを読む。読むバイトの列・読む点の数・書くバイトと順は元と同じ。
x / 6 と x % 6 は元と同じ stub (0x2b5440 / 0x2b5400) で求め、行の番地は元と同じく 16 ビットの掛け算で求める。
    外すとき: MODS_NO_BLITFAST=1
"""
import hashlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ENTRY, END = 0x27380c, 0x273b48
BODY_SHA = '1196fecf38187efa'        # 0x27380c-0x273b48 の sha256 の頭 (ほかの改造を当てた後の形。割り算と余りの定数が dispfast の stub に替わっている)
LITS = dict(div=0x273934, mod=0x273938, fb=0x27393c, tbl1=0x273940, tbl2=0x273b44)
EXPECT = dict(fb=0x10549f0, tbl1=0x23fdd8, tbl2=0x23fdd0)
ORG, LIMIT = 0x2d5a00, 0x2d5c00      # 空きフラッシュ (meterloop 0x2d5800〜0x2d5a00 の後ろ、notefix 0x2d6000 の前)

CODE = """
; r8 = x % 6、r9 = x / 6、r10 = 白黒を逆にするか、r11 = 行、r12 = 裏の絵の番地、r13 = 絵の記述、r14 = 絵のバイトの番地
; r2 = 出力を組む、r3 = 行の残りの点、r4 = 絵のバイト (<< 24、番兵つき)、r6 = 数え、r7 = 0x80000000 (番兵だけ)
; @(0,r15) = x、@(4,r15) = y、@(8,r15) = 1 行のバイト数
blit:   mov.l   r14,@-r15
        mov.l   r13,@-r15
        mov.l   r12,@-r15
        mov.l   r11,@-r15
        mov.l   r10,@-r15
        mov.l   r9,@-r15
        mov.l   r8,@-r15
        sts.l   pr,@-r15
        sts.l   macl,@-r15
        add     #-12,r15
        mov     r6,r13
        exts.w  r7,r10
        mov.l   r5,@(4,r15)
        exts.w  r4,r1
        mov.l   r1,@r15
        mov.l   #0x{div:x},r3
        jsr     @r3                 ; x / 6 (元と同じ stub)
        mov     #6,r0
        exts.w  r0,r9
        mov.l   @r15,r1
        mov.l   #0x{mod:x},r3
        jsr     @r3                 ; x % 6
        mov     #6,r0
        exts.w  r0,r8
        mov.b   @r13,r0
        add     #7,r0
        shar    r0
        shar    r0
        shar    r0
        exts.w  r0,r0
        mov.l   r0,@(8,r15)         ; 1 行のバイト数 (元と同じく (幅 + 7) >> 3 の 16 ビット)
        mov.b   @(1,r13),r0
        cmp/pl  r0
        bf      done
        mov     #0,r11
        mov     #1,r7
        rotr    r7                  ; r7 = 0x80000000
row:    mov.l   @(4,r15),r0
        add     r11,r0
        mov     #27,r1
        muls.w  r1,r0
        sts     macl,r0
        add     r9,r0
        exts.w  r0,r0               ; (元はここを 16 ビットで持つ)
        mov.l   #0x{fb:x},r12
        add     r0,r12
        mov.l   @(8,r15),r0
        muls.w  r11,r0
        sts     macl,r14
        mov.l   @(4,r13),r0
        add     r0,r14
        mov     r7,r4               ; 空: 最初の点で読む
        mov.b   @r13,r3             ; 残りの点 (幅)
        mov     r8,r0
        cmp/pl  r0
        bf      mid
        mov     #6,r6               ; 頭: 6 − x % 6 点 (幅を超えても読む)
        sub     r0,r6
        sub     r6,r3
        bsr     pix
        mov     #0,r2
        shll2   r2
        mov.l   #0x{tbl1:x},r1
        mov     r8,r0
        mov.b   @(r0,r1),r1
        mov.b   @r12,r0
        and     r1,r0
        or      r2,r0
        mov.b   r0,@r12
        add     #1,r12
mid:    mov     #6,r0
        cmp/ge  r0,r3
        bf      tail
midl:   mov     #6,r6
        bsr     pix
        mov     #0,r2
        shll2   r2
        mov.b   r2,@r12
        add     #1,r12
        add     #-6,r3
        mov     #6,r0
        cmp/ge  r0,r3
        bt      midl
tail:   cmp/pl  r3
        bf      rnext
        mov     r3,r6
        bsr     pix
        mov     #0,r2
        mov     #6,r6
        sub     r3,r6               ; 残りは 0 で埋める
tz:     shll    r2
        dt      r6
        bf      tz
        shll2   r2
        mov.l   #0x{tbl2:x},r1
        mov     r3,r0
        mov.b   @(r0,r1),r1
        mov.b   @r12,r0
        and     r1,r0
        or      r2,r0
        mov.b   r0,@r12
rnext:  add     #1,r11
        mov.b   @(1,r13),r0
        cmp/ge  r0,r11
        bf      row
done:   add     #12,r15
        lds.l   @r15+,macl
        lds.l   @r15+,pr
        mov.l   @r15+,r8
        mov.l   @r15+,r9
        mov.l   @r15+,r10
        mov.l   @r15+,r11
        mov.l   @r15+,r12
        mov.l   @r15+,r13
        rts
        mov.l   @r15+,r14

; ---- r6 点 (1 以上) を r2 の下へ送る。r0 / r1 を使う
pix:    cmp/eq  r7,r4
        bt      pfill
pgo:    shll    r4
        rotcl   r2
        dt      r6
        bf      pix
        rts
        nop
pfill:  mov.b   @r14+,r4            ; 次の絵のバイト
        mov     r10,r0
        cmp/eq  #1,r0
        bf      pnoinv
        not     r4,r4
pnoinv: shll16  r4
        shll8   r4
        mov     r7,r1
        shlr8   r1
        bra     pgo
        or      r1,r4               ; 番兵
        .pool
"""


def image_patches(img):
    rd = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
    sha = hashlib.sha256(img[ENTRY - BASE:END - BASE]).hexdigest()[:16]
    assert sha == BODY_SHA, f'blit fn {sha}'
    v = {k: rd(a) for k, a in LITS.items()}
    for k, e in EXPECT.items():
        assert v[k] == e, (k, hex(v[k]))
    assert all(b == 0xff for b in img[ORG - BASE:LIMIT - BASE]), 'not free'
    code, _ = SA.assemble(ORG, CODE.format(**v))
    assert ORG + len(code) <= LIMIT, hex(ORG + len(code))
    hook = bytes.fromhex('d001402b00090009') + ORG.to_bytes(4, 'big')   # 0x27380c: 定数は 0x273814
    return [(ORG - BASE, code), (ENTRY - BASE, hook)]


if __name__ == '__main__':
    img = open(sys.argv[1], 'rb').read()
    print(hashlib.sha256(img[ENTRY - BASE:END - BASE]).hexdigest()[:16])
