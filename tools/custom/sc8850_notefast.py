#!/usr/bin/env python3
"""USB のノート・オン / オフを SCRX を通さずに ASGN のリングへ (2026-10-21、Build 0100。実機は未試験)。

元の流れ: USB0 (usbfast の受信ループ) が 4 バイトのパケットを列 5 へ (0x25a846) → SCRX (0x25a608) が取り出して解釈し (0x25a7b4 / 0x258fdc /
0x258e70)、振り分けて (0x25a954) ASGN のリングへ 8 バイト書く (0x2040a0、空だったリングなら ASGN を起こす)。1 メッセージ 約 70 µs。
塊では ASGN が最初の音に取りかかる前に、SCRX がすべてのメッセージを処理し終える。

ノート・オン / オフでリングに入る 8 バイト (エミュで確かめた):
  [00][鍵][ポート << 4 | チャンネル][強さ (ノート・オフは 0)]  [00][00][ff][ff]
SCRX がその間に書くのは、入力元ごとの組み立て場所 (毎回書き直す)、列の読み位置、リング、RTOS の合図だけ (MIDI 出力や表示はない)。

近道 (FAST、USB0 の受信ループが 4 バイトそろうたびに呼ぶ。r4 = パケット [ケーブル << 4 | CIN][ステータス][データ 1][データ 2]):
  CIN が 9 か 8 で、ステータスの上位 4 ビットが CIN と同じ、データが 7 ビット、
  列 5 が空 (読み位置 0x1020540 = 書き込み位置 0x1020542)、SCRX が処理中でない (BUSY = 0) とき、8 バイトを作って 0x2040a0 を呼び、
  SCRX と同じく 0x93f0 で ASGN を起こして T = 1 (0x2040a0 の中の合図はリングがほぼ満杯のときだけ)。
  ほかは T = 0 (元どおり列 5 へ)。
SCRX が処理中かどうか: SCRX が合図を待つ呼び出し (0x25a608 の中、定数 0x25a6c4 → 0x2d5416) を WRAP で包み、待つ直前に BUSY = 0、起きたら BUSY = 1。
列が空でも SCRX が取り出した 1 通を処理している途中なら、近道すると順番が入れ替わるため。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2de300, 0x2de400            # 空きフラッシュ
BUSY = 0x100f080                           # DRAM の空き (DIAG 0x100f000-0x100f01f の後ろ、曲を流しても誰も書かない)
QUEUE5_RD, QUEUE5_WR = 0x1020540, 0x1020542
RING_PUT = 0x2040a0
RING_W, RING_MAX = 0x1052000, 64                 # リングの書き込み位置 (+2 が読み出し位置、どちらも下位 8 ビット)、近道してよい未処理の上限
WAKE_ASGN = 0x93f0                         # SCRX の振り分け 0x25aa8e が 0x2040a0 のあとに跳ぶ先 (ASGN のタスク 0xfffff0cc に 0x8000)
SCRX_WAIT_LITERAL, SCRX_WAIT = 0x25a6c4, 0x2d5416

SRC = f"""
fast:   mov     r4,r0
        shlr16  r0
        shlr8   r0                  ; [ケーブル << 4 | CIN]
        mov     r0,r6
        and     #15,r0
        cmp/eq  #9,r0
        bt      cin
        cmp/eq  #8,r0
        bf      no
cin:    mov     r0,r7               ; CIN
        mov     r4,r0
        shlr16  r0
        extu.b  r0,r0               ; ステータス
        mov     r0,r1
        shlr2   r1
        shlr2   r1                  ; 上位 4 ビット
        cmp/eq  r7,r1
        bf      no
        mov     r4,r1
        mov.l   #0x00008080,r2
        tst     r2,r1               ; データ 1 / 2 は 7 ビット
        bf      no
        mov.l   #0x{QUEUE5_RD:x},r1
        mov.w   @r1,r2
        mov.w   @(2,r1),r0
        cmp/eq  r0,r2               ; 列 5 が空
        bf      no
        mov.l   #0x{BUSY:x},r1
        mov.b   @r1,r0
        tst     r0,r0               ; SCRX は待っている
        bf      no
        mov.l   #0x{RING_W:x},r1       ; ASGN のリングの未処理が RING_MAX 未満 (元の流れではリングは 1 個以下で、あふれは列 5 と USB で待つ。
        mov.w   @(2,r1),r0          ;  近道は優先度の高い USB0 から入れるので、ここで歯止めをかけないとブラック MIDI でリング 256 個があふれる)
        mov     r0,r2               ; 読み出し位置
        mov.w   @r1,r0              ; 書き込み位置
        sub     r2,r0
        extu.b  r0,r0
        mov     #{RING_MAX},r2
        cmp/hs  r2,r0
        bt      no
        mov     r4,r0               ; ステータス (r0 の下位) からチャンネル、r6 の上位 4 ビットからポート
        shlr16  r0
        and     #15,r0
        mov     r0,r1
        mov     r6,r0
        and     #0xf0,r0
        or      r0,r1               ; ポート << 4 | チャンネル
        shll8   r1
        mov     r4,r0
        shlr8   r0
        extu.b  r0,r2               ; 鍵
        shll16  r2
        or      r2,r1
        mov     r7,r0
        cmp/eq  #8,r0
        bt      off
        extu.b  r4,r0               ; 強さ (ノート・オン)
        or      r0,r1
off:    sts.l   pr,@-r15
        mov     #-1,r0
        extu.w  r0,r0
        mov.l   r0,@-r15            ; +4: 0000ffff
        mov.l   r1,@-r15            ; +0: 00 鍵 ポート/チャンネル 強さ
        mov.l   #0x{RING_PUT:x},r0
        jsr     @r0
        mov     r15,r4
        mov.l   #0x{WAKE_ASGN:x},r0    ; SCRX と同じく ASGN に合図 0x8000 (内蔵 ROM 0x93f0 → 表 0x200424 → 0x204a50)
        jsr     @r0
        nop
        add     #8,r15
        lds.l   @r15+,pr
        rts
        sett
no:     rts
        clrt
; ---- SCRX の合図の待ちを包む: 待つ直前に BUSY = 0、起きたら BUSY = 1 (r0 = 待ちの戻り値はそのまま)
wrap:   sts.l   pr,@-r15
        mov.l   #0x{BUSY:x},r1
        mov     #0,r2
        mov.b   r2,@r1
        mov.l   #0x{SCRX_WAIT:x},r1
        jsr     @r1
        nop
        mov.l   #0x{BUSY:x},r1
        mov     #1,r2
        mov.b   r2,@r1
        lds.l   @r15+,pr
        rts
        nop
"""


def code():
    c, labels = SA.assemble(ORG, SRC)
    assert ORG + len(c) <= LIMIT
    return c, labels


def fast_addr():
    return code()[1]['fast']


def image_patches(img=None):
    c, labels = code()
    if img is not None:
        assert all(b == 0xff for b in img[ORG - BASE:ORG - BASE + len(c)]), 'not free'
    return [(ORG - BASE, c), (SCRX_WAIT_LITERAL - BASE, labels['wrap'].to_bytes(4, 'big'))]
