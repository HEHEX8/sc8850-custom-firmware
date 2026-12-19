#!/usr/bin/env python3
"""SERV の 1 巡で、負荷によらず毎回払う分を詰める (2026-12-17、第 118 回、Build 0159、開発版)。
2026-12-19 (Build 0166): 枠の処理を呼び出しでなくその場に置く (5 の qa / qb)。パートの見回り (3) とタイマー (4) は何もしないパートを 2 つずつ見る。ボイスを 2 本ずつ見る案と跳び先を 4 の倍数に揃える案は、エミュで得にならず外した。
2026-12-19 (Build 0165): 枠のループ 0x21f588 をまるごと作り直し (5)、slotskip の検査と枠の処理を中に取り込む。空の枠は 2 つずつ見る。
2026-12-19 (Build 0164): ボイスのつなぎ 0x21f118 と部分コピー 0x2de600 をボイスのループに取り込む (実機で 2 パート −5.6 %、満杯に近い負荷 −5〜7 %)。
2026-12-18 (Build 0163): パートのタイマー (4) とパートの見回り (3) で、何もしないパートの間はパートの数を呼び直さない (実機で 1 巡 約 −1.5 %)。
2026-12-18 (Build 0162): 鳴っていないボイスの間は内側のループ iloop だけを回す (定数を外で用意、実機で 1 巡 約 −2 %、xgkeep の直しと合わせて)。

ユーザー: 「SERV が余りを全て使ってその処理をしているのであれば、そいつが思う存分回せるようにしてあげよう」。
調べ: local/analysis/serv_room/README.md (1 巡のうち 1 割強が、鳴っていないボイス・空の枠・何もしないパートの見回り)。

1. ボイスのループ 0x21f68e (128 本): 元は 1 本ごとに割り込みを止め、旗 +2 に 0 を書き、状態 +0x148 を見る。
   状態 0 なら割り込みを許して次へ。ここでは先に +0x148 と +2 を割り込みを止めずに読み、どちらも 0 なら次へ進む。
   元の処理が書くのは、すでに 0 の +2 に 0 だけなので、結果は同じ。読んだ後に別のタスクが書き換えた場合も、
   元の処理で「割り込みを許した直後に書き換わった」のと同じ扱いになる。それ以外は元の処理をそのまま行う。
   0x21f68e の頭を新しいループへの跳びに替える (0x21f65c は 0x21f68e へ bra で入る)。
2. 枠のループ 0x21f588 (256 枠): 空の枠の「次へ」を 6 命令のループにする (128 をレジスターに置き、dt と bf/s)。
   0x21f62a (どの枠の後もここへ来る) を新しいループへの跳びに替え、入口の bra 0x21f630 を bra 0x21f5a4 に替える。
   音のある枠は元どおり、頭の跳び先 (定数 0x21f5b0、slotskip) へ r0 = 状態で跳ぶ。
   (一度「元と同じ意味の対照でも結果が変わる」と見えたが、xptrace の progpatch が台本のどこにあっても起動前に当たるためで、
   比べ方の誤りだった。pokeram で呼ぶ直前に当て、解読済みの命令を捨てると、対照も新しいループも元と一致する)
3. パートの見回り 0x21f4ea (1 巡に 1 回): 元はパートごとにタスクの切り替えを止め (0x2ab0)、+0x39a が 0 でなければ 0xb92c を呼び、
   切り替えを許す (0x2b38、待っていたタスクへの切り替えはここで起きる)。ここでは +0x39a を先に読み、0 なら止めも許しもせずに次へ。
   0 でなければ元どおり (止めてから読み直す)。呼び先の定数 (canary の stub 0x2b772c、なければ 0x21f744) を差し替える。
"""
# 確かめ方: local/analysis/serv_room/slotequiv.py と funcequiv.py (曲の同じ時点の状態から、割り込みを止めて 1 回呼び、DRAM に残る値を比べる)
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2d1400, 0x2d1800            # 空きフラッシュ (pronfast の CLONE 0x2d1000-0x2d13b4 の後ろ、bitmapfx の QSTUB 0x2d1800 の手前)
VOICE_LOOP = 0x21f68e
SLOT_NEXT, SLOT_HEAD, SLOT_ENTRY_BRA, SLOT_EPILOGUE = 0x21f62a, 0x21f5a4, 0x21f5a0, 0x21f634
SLOT_STUB_LITERAL = 0x21f5b0               # 音のある枠の跳び先 (slotskip)
VOICE_LITERALS = {'other': 0x21f748, 'voice': 0x21f74c, 'f7dc': 0x21f750}
PART_LOOP = 0x21f4ea
PART_LITERALS = (0x2b772c, 0x21f744)       # 0x21f4ea を呼ぶ定数 (servram の canary の stub、なければ 1 巡の枠)
SLOT = not os.environ.get('SERVTIGHT_NO_SLOT')   # 2 を入れるか
# 2026-12-18 (Build 0163): パートのタイマー 0x21f754 の 64 パートのループ。頭 0x21f786 に入るとき r0 = パートの数 (exts.w 済み)。
# 何もしないパート (+0x438 が 0) の間は、パートの数を返す関数 (ポインター 0x10005dc) を呼び直さずに 4 の内側のループで進める
TIMER_HEAD, TIMER_ACT, TIMER_TAIL, TIMER_EXIT = 0x21f786, 0x21f796, 0x21f7d6, 0x21f7e6
TIMER = not os.environ.get('SERVTIGHT_NO_TIMER')

SRC_VOICE_OLD = """
; ---- 1. ボイスのループ (r4 = 1 巡の初めの値、元の 0x21f68e と同じ形)
voice:  mov.l   r14,@-r15
        mov.l   r13,@-r15
        mov     r4,r14
        mov.l   r12,@-r15
        mov     #0,r13
        mov.l   r11,@-r15
        mov.l   r10,@-r15
        mov.l   r9,@-r15
        sts.l   pr,@-r15
        mov.w   #128,r12
        mov.l   #0x{other:x},r9
        mov.l   #0x{voicefn:x},r10
        mov.l   #0x{f7dc:x},r11
vloop:  mov.w   #0x148,r0           ; 2026-12-18 (Build 0162): 鳴っていないボイスの間は内側の iloop だけを回す。定数は外で用意し、
        mov     r14,r5              ; r5 = 状態のバイト (+0x148) を r14 と並べて進める (ROM の関数を呼ばないので r3 / r5 は保たれる)
        add     r0,r5
        mov.w   #0x1e4,r3
iloop:  mov.b   @r5,r1              ; 状態 (割り込みを止めずに読む)
        mov.b   @(2,r14),r0         ; 旗
        or      r1,r0
        tst     r0,r0
        bf      vact                ; どちらかが 0 でない: 元の処理へ
        dt      r12                 ; どちらも 0: 元の処理は +2 に 0 を書くだけ
        add     r3,r5
        bf/s    iloop
        add     r3,r14
        bra     vend
        nop
vact:
        mov.w   #0xff0f,r3          ; ---- ここから元の 0x21f6a8-0x21f70a と同じ
        stc     sr,r0
        and     r3,r0
        or      #0x70,r0
        ldc     r0,sr
        mov     r13,r0
        mov.b   r0,@(2,r14)
        mov.w   #0x148,r0
        mov.b   @(r0,r14),r0
        extu.b  r0,r0
        cmp/eq  #0,r0
        bt      vs0
        cmp/eq  #1,r0
        bt      vs1
        bra     vother
        nop
vs0:    mov.w   #0xff0f,r3
        stc     sr,r0
        and     r3,r0
        ldc     r0,sr
        bra     vnext
        nop
vs1:    mov.b   @(4,r14),r0
        tst     r0,r0
        bt      vs1b
        mov     r13,r0
        mov.b   r0,@(4,r14)
        mov.w   #0x178,r0
        mov.b   @(r0,r14),r3
        tst     r3,r3
        bt      vs1a
        jsr     @r11
        mov     r14,r4
        bra     vnext
        nop
vs1a:   mov     r14,r4
        mov.w   #0x1c8,r0
        mov.l   @(r0,r4),r3
        add     #-4,r0
        mov.l   r3,@(r0,r4)
vs1b:   mov.w   #0xff0f,r2
        stc     sr,r0
        and     r2,r0
        ldc     r0,sr
        jsr     @r10
        mov     r14,r4
        bra     vnext
        nop
vother: jsr     @r9
        mov     r14,r4
vnext:  mov.w   #0x1e4,r3
        dt      r12
        bf/s    vloop
        add     r3,r14
vend:   lds.l   @r15+,pr
        mov.l   @r15+,r9
        mov.l   @r15+,r10
        mov.l   @r15+,r11
        mov.l   @r15+,r12
        mov.l   @r15+,r13
        rts
        mov.l   @r15+,r14
        .pool

"""

SRC_VOICE_NEW = """
; ---- 1. ボイスのループ、ボイスのつなぎ 0x21f118 と部分コピー 0x2de600 を中に取り込んだ版 (2026-12-19、Build 0164)
; r8 = 割り込みを許す SR、r9 = 止める SR (1 巡の初めに 1 回だけ作る)、r10 = 0x{b8f0:x}、r11 = 写しの入口 0x796 (16 ロング)、r13 = 0x7ce (2 ロング)
voice:  mov.l   r14,@-r15
        mov.l   r13,@-r15
        mov     r4,r14
        mov.l   r12,@-r15
        mov.l   r11,@-r15
        mov.l   r10,@-r15
        mov.l   r9,@-r15
        mov.l   r8,@-r15
        sts.l   pr,@-r15
        mov.w   #128,r12
        stc     sr,r8               ; 元は止め・許しのたびに stc / and / or で作る (T 以外の旗は 1 巡の間変わらない)
        mov.w   #0xff0f,r0
        and     r0,r8
        mov     r8,r9
        mov     #0x70,r0
        or      r0,r9
        mov.l   #0x{b8f0:x},r10
        mov.l   #0x796,r11
        mov.l   #0x7ce,r13
vloop:  mov.w   #0x148,r0           ; 鳴っていないボイスの間は内側のループだけを回す (Build 0162 から)
        mov     r14,r5              ; r5 = 状態のバイト (+0x148)
        add     r0,r5
        mov.w   #0x1e4,r3
iloop:  mov.b   @r5,r1              ; 状態 (割り込みを止めずに読む)
        mov.b   @(2,r14),r0         ; 旗
        or      r1,r0
        tst     r0,r0
        bf      vact
        dt      r12
        add     r3,r5
        bf/s    iloop
        add     r3,r14
        bra     vend
        nop
vact:   ldc     r9,sr               ; ---- ここから元の 0x21f6a8-0x21f70a と同じ
        mov     #0,r0
        mov.b   r0,@(2,r14)
        mov.w   #0x148,r0
        mov.b   @(r0,r14),r0
        extu.b  r0,r0
        cmp/eq  #0,r0
        bt      vs0
        cmp/eq  #1,r0
        bt      vs1
        mov.l   #0x{other:x},r3
        jsr     @r3
        mov     r14,r4
        bra     vnext
        nop
vs0:    ldc     r8,sr
        bra     vnext
        nop
vs1:    mov.b   @(4,r14),r0
        tst     r0,r0
        bt      vs1b
        mov     #0,r0
        mov.b   r0,@(4,r14)
        mov.w   #0x178,r0
        mov.b   @(r0,r14),r3
        tst     r3,r3
        bt      vs1a
        mov.l   #0x{f7dc:x},r3
        jsr     @r3
        mov     r14,r4
        bra     vnext
        nop
vs1a:   mov     r14,r4
        mov.w   #0x1c8,r0
        mov.l   @(r0,r4),r3
        add     #-4,r0
        mov.l   r3,@(r0,r4)
; ---- ボイスのつなぎ (元の 0x21f118)。元はここで割り込みを許してから呼び、呼ばれた側がすぐ止め直して旗 +2 を見る。
; ここでは止めたまま入る。旗は vact で 0 にしてから止めたままなので、0x21f136 の検査は要らない
; (元で「許した間に割り込みが旗を立てた」場合は、少し後の 0x21f222 の検査で同じ道へ行く)
vs1b:   mov.w   #0xfa,r0            ; 元 0x21f138: r13 + 0xee のワードが 0xffff か
        mov.w   @(r0,r14),r0
        cmp/eq  #-1,r0
        bf      vgb7ae
        mov.l   #0x{f842:x},r3
        jsr     @r3
        mov     r14,r4
        mov.w   #0xac,r0            ; 元 0x21f154: r13 + 0xa0
        mov.l   @(r0,r14),r2
        tst     r2,r2
        bf      vgmain
        mov.l   #0x{rare:x},r3      ; 稀な道: 元の関数の中 (0x21f15c) へ、元と同じ積み方で入る
        bsr     vorig
        nop
        bra     vnext
        nop
vgb7ae: mov.l   #0x{b7ae:x},r3      ; 元 0x21f142: 割り込みを止めたまま 0x{b7ae:x} へ
        jsr     @r3
        mov     r14,r4
        bra     vnext
        nop
        .pool                       ; 関数が長いので途中にも定数を置く
vorig:  mov.l   r14,@-r15
        mov.l   r13,@-r15
        sts.l   pr,@-r15
        mov     r14,r13
        jmp     @r3
        add     #12,r13
vgmain: ldc     r8,sr               ; 元 0x21f1b8
        mov.l   #0x{work:x},r1      ; 部分コピーの写し入れ (元 0x2de60c-0x2de62e、r1 = 書き先、r2 = 読み元)
        mov     r14,r2
        add     #12,r2
        jsr     @r11                ; 0x796 は r0 だけを使い、rts の遅延枠で r3 を積みから戻す
        mov.l   r11,@-r15
        add     #64,r1
        add     #64,r2
        jsr     @r11
        mov.l   r11,@-r15
        add     #64,r1
        add     #64,r2
        jsr     @r13
        mov.l   r13,@-r15
        add     #96,r1
        add     #96,r2
        mov.l   #0x7c2,r3
        jsr     @r3
        mov.l   r3,@-r15
        mov.w   #0x149,r0           ; 元 0x21f1cc
        mov.b   @(r0,r14),r0
        cmp/eq  #1,r0
        bf      vg1
        mov.l   #0x{b834:x},r2
        jsr     @r2
        mov     r14,r4
vg1:    mov.l   #0x{dbe2:x},r3
        jsr     @r3
        mov     r14,r4
        jsr     @r10
        mov     r14,r4
        tst     r0,r0
        bf      vnext
        mov.l   #0x{e544:x},r3
        jsr     @r3
        mov     r14,r4
        jsr     @r10
        mov     r14,r4
        tst     r0,r0
        bf      vnext
        mov.l   #0x{d448:x},r3
        jsr     @r3
        mov     r14,r4
        jsr     @r10
        mov     r14,r4
        tst     r0,r0
        bf      vnext
        mov.l   #0x{e05c:x},r2
        jsr     @r2
        mov     r14,r4
        mov.l   #0x{e092:x},r3
        jsr     @r3
        mov     r14,r4
        ldc     r9,sr               ; 元 0x21f218
        mov.b   @(2,r14),r0
        tst     r0,r0
        bt      vg2
        mov     #0,r0
        mov.b   r0,@(2,r14)
        mov.l   #0x{f89e:x},r3      ; 元 0x21f228: 止めたまま 0x{f89e:x} へ
        jsr     @r3
        mov     r14,r4
        bra     vnext
        nop
vg2:    mov.l   #0x{work:x},r2      ; 写し戻し (元 0x2de63a-0x2de68e、r2 = 読み元、r1 = 書き先)
        mov     r14,r1
        add     #12,r1
        jsr     @r11
        mov.l   r11,@-r15
        add     #64,r1
        add     #64,r2
        jsr     @r11
        mov.l   r11,@-r15
        add     #64,r1
        add     #64,r2
        mov.l   #0x7d2,r3
        jsr     @r3
        mov.l   r3,@-r15
        add     #16,r1
        add     #16,r2
        jsr     @r13
        mov.l   r13,@-r15
        add     #16,r1
        add     #16,r2
        jsr     @r13
        mov.l   r13,@-r15
        add     #16,r1
        add     #16,r2
        jsr     @r13
        mov.l   r13,@-r15
        add     #16,r1
        add     #16,r2
        jsr     @r13
        mov.l   r13,@-r15
        add     #16,r1
        add     #16,r2
        jsr     @r13
        mov.l   r13,@-r15
        add     #16,r1
        add     #16,r2
        mov.l   #0x7c6,r3
        jsr     @r3
        mov.l   r3,@-r15
        mov.w   #0xac,r0            ; 元 0x21f244
        mov.l   @(r0,r14),r1
        tst     r1,r1
        bf      vg3
        mov.w   #0x4080,r1
        mov.w   #0xb0,r0
        mov.l   r1,@(r0,r14)
vg3:    mov.b   @(6,r14),r0
        mov.l   #0x{f99e:x},r3
        jsr     @r3
        extu.b  r0,r4
        mov.l   #0x{f392:x},r2
        jsr     @r2
        mov     r14,r4
        ldc     r8,sr               ; 元 0x21f260
vnext:  mov.w   #0x1e4,r3           ; 関数が長く bf/s が vloop に届かないので bt/s と bra
        dt      r12
        bt/s    vend
        add     r3,r14
        bra     vloop
        nop
vend:   lds.l   @r15+,pr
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

SRC_SLOT_NEW = """
; ---- 5. 枠のループ 0x21f588 をまるごと作り直した版 (2026-12-19、Build 0165)。slotskip 0x2de700 の検査と 0x21f5b6-0x21f628 の処理を中に取り込む
; r8 = 割り込みを許す SR、r9 = 止める SR、r10 = 68 B の写し (内蔵 RAM、r0 / r1 だけを壊す)、r11 = 0x0000ffff、r12 = 作業場所、
; r13 = 残りの組 (2 枠で 1 組)、r14 = 枠
slot:   mov.l   r14,@-r15
        mov.l   r13,@-r15
        mov.l   r12,@-r15
        mov.l   r11,@-r15
        mov.l   r10,@-r15
        mov.l   r9,@-r15
        mov.l   r8,@-r15
        sts.l   pr,@-r15
        mov.l   #0x{slotbase:x},r3  ; 枠の先頭を返す関数のポインター (元 0x21f592)
        mov.l   @r3,r14
        jsr     @r14
        mov     #0,r4
        mov     r0,r14
        stc     sr,r8
        mov.w   #0xff0f,r0
        and     r0,r8
        mov     r8,r9
        mov     #0x70,r0
        or      r0,r9
        mov.l   #0x{copy68:x},r10
        mov.l   #0x{swork:x},r12
        mov.l   #0x0000ffff,r11
        mov.w   #128,r13
spair:  mov.w   #0x82,r3            ; 空の枠は 2 つずつ見る (r14 = 偶数番の枠、r5 = その次の枠の旗 +2)
        mov     r14,r5
        add     r3,r5
        mov.w   #0x100,r2
spl:    mov.b   @(2,r14),r0
        mov.b   @r5,r1
        or      r0,r1
        tst     r1,r1
        bf      shit
        add     r2,r14
        dt      r13
        bf/s    spl
        add     r2,r5
        bra     sdone
        nop
shit:   tst     r0,r0               ; 偶数番が 0 でなければ処理する (2026-12-19、Build 0166: 処理はその場に置く、呼び出しの出入りを省く)
        bt      sodd
qa:
        ldc     r9,sr
        mov.b   @(2,r14),r0         ; 止めてから読み直す
        tst     r0,r0
        bt      qalow               ; 0 になっていた: 元 0x21f60e
        mov     r14,r1
        add     #28,r1
        mov.l   @r1,r2
        cmp/eq  r11,r2
        bf      qado
        mov.l   @(4,r1),r2
        swap.w  r11,r3              ; 0xffff0000
        cmp/eq  r3,r2
        bf      qado
        mov.l   @(8,r1),r2
        tst     r2,r2
        bf      qado
        mov.l   @(12,r1),r2
        tst     r2,r2
        bf      qado
        mov.l   @(16,r1),r2
        shlr16  r2
        tst     r2,r2
        bf      qado
        mov.l   @(56,r1),r2
        tst     r2,r2
        bf      qado
        mov.l   @(60,r1),r2
        mov     #-1,r3
        cmp/eq  r3,r2
        bf      qado
qaclr:  mov     #0,r0               ; 元 0x21f60a: +1 を 0 にして許す
        mov.b   r0,@(1,r14)
qalow:  ldc     r8,sr
        bra     sodd
        nop
qado:   cmp/eq  #1,r0               ; 元 0x21f5b6: 状態 1 なら 0x{c338:x}、ほかは 0x{c8e6:x}
        bf      qab
        mov.l   #0x{c338:x},r3
        bra     qac
        nop
qab:    mov.l   #0x{c8e6:x},r3
qac:    mov     #0,r0
        mov.b   r0,@(1,r14)
        ldc     r8,sr
        mov     r12,r1              ; 枠 +28 から作業場所へ 68 B
        mov     r14,r2
        add     #28,r2
        jsr     @r10
        mov     #68,r0
        jsr     @r3                 ; 写しは r3 を保つ
        mov     r14,r4
        ldc     r9,sr               ; 元 0x21f5fa
        mov.b   @(1,r14),r0
        tst     r0,r0
        bf      qaclr
        mov     r14,r1              ; 作業場所から枠 +28 へ書き戻す (元 0x21f616)
        add     #28,r1
        mov     r12,r2
        jsr     @r10
        mov     #68,r0
        bra     qalow
        nop
sodd:   mov.w   #0x80,r3            ; 奇数番は、偶数番の処理の後に読み直す (元と同じ順)
        add     r3,r14
        mov.b   @(2,r14),r0
        tst     r0,r0
        bt      seven
qb:
        ldc     r9,sr
        mov.b   @(2,r14),r0         ; 止めてから読み直す
        tst     r0,r0
        bt      qblow               ; 0 になっていた: 元 0x21f60e
        mov     r14,r1
        add     #28,r1
        mov.l   @r1,r2
        cmp/eq  r11,r2
        bf      qbdo
        mov.l   @(4,r1),r2
        swap.w  r11,r3              ; 0xffff0000
        cmp/eq  r3,r2
        bf      qbdo
        mov.l   @(8,r1),r2
        tst     r2,r2
        bf      qbdo
        mov.l   @(12,r1),r2
        tst     r2,r2
        bf      qbdo
        mov.l   @(16,r1),r2
        shlr16  r2
        tst     r2,r2
        bf      qbdo
        mov.l   @(56,r1),r2
        tst     r2,r2
        bf      qbdo
        mov.l   @(60,r1),r2
        mov     #-1,r3
        cmp/eq  r3,r2
        bf      qbdo
qbclr:  mov     #0,r0               ; 元 0x21f60a: +1 を 0 にして許す
        mov.b   r0,@(1,r14)
qblow:  ldc     r8,sr
        bra     seven
        nop
qbdo:   cmp/eq  #1,r0               ; 元 0x21f5b6: 状態 1 なら 0x{c338:x}、ほかは 0x{c8e6:x}
        bf      qbb
        mov.l   #0x{c338:x},r3
        bra     qbc
        nop
qbb:    mov.l   #0x{c8e6:x},r3
qbc:    mov     #0,r0
        mov.b   r0,@(1,r14)
        ldc     r8,sr
        mov     r12,r1              ; 枠 +28 から作業場所へ 68 B
        mov     r14,r2
        add     #28,r2
        jsr     @r10
        mov     #68,r0
        jsr     @r3                 ; 写しは r3 を保つ
        mov     r14,r4
        ldc     r9,sr               ; 元 0x21f5fa
        mov.b   @(1,r14),r0
        tst     r0,r0
        bf      qbclr
        mov     r14,r1              ; 作業場所から枠 +28 へ書き戻す (元 0x21f616)
        add     #28,r1
        mov     r12,r2
        jsr     @r10
        mov     #68,r0
        bra     qblow
        nop
seven:  mov.w   #0x80,r3            ; 関数が長く bf/s が spair に届かないので bt/s と bra
        dt      r13
        bt/s    sdone
        add     r3,r14
        bra     spair
        nop
sdone:  lds.l   @r15+,pr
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

SRC = """
; ---- 2. 枠のループの「次へ」(r11 = 残りの枠、r14 = 今の枠。元の 0x21f62a-0x21f632 と同じ数え方)
snext:  mov.w   #128,r3
        dt      r11
        bf/s    sloop
        add     r3,r14
        bra     sfin
        nop
sloop:  mov.b   @(2,r14),r0
        tst     r0,r0
        bf      sact
        dt      r11
        bf/s    sloop
        add     r3,r14
sfin:   mov.l   #0x{epilogue:x},r1
        jmp     @r1
        nop
sact:   mov.l   #0x{slotstub:x},r3  ; 元の 0x21f5aa と同じ (r0 = 状態、r3 = 跳び先)
        jmp     @r3
        nop
        .pool

; ---- 3. パートの見回り (元の 0x21f4ea と同じ形、+0x39a が 0 のパートは切り替えを止めずに次へ)
part:   mov.l   r14,@-r15
        mov.l   r13,@-r15
        mov.l   r12,@-r15
        mov.l   r11,@-r15
        mov.l   r10,@-r15
        mov.l   r9,@-r15            ; 2026-12-18 (Build 0163): r9 = パートの数 (何もしないパートの間は呼び直さない)
        sts.l   pr,@-r15
        mov.l   #0x1000598,r3
        mov.l   @r3,r14
        jsr     @r14
        nop
        mov     r0,r14              ; パートの先頭
        mov.l   #0x2b38,r10
        mov.l   #0x2ab0,r11
        mov.l   #0x10005d8,r12
        mov.l   @r12,r2
        jsr     @r2
        mov     #0,r13
        exts.w  r0,r0
        cmp/pl  r0
        bf      pdone
        mov     r0,r9
ploop:  mov.w   #0x39a,r0           ; 2026-12-19 (Build 0166): 何もしないパートは 2 つずつ見る (r1 = 残りの組、r5 = 次のパート)
        mov.w   #0x450,r3
        mov     r9,r1
        sub     r13,r1
        shlr    r1
        tst     r1,r1
        bt      plast
        mov     r14,r5
        add     r3,r5
        mov     r3,r6
        add     r3,r6
ppair:  mov.w   @(r0,r14),r2
        mov.w   @(r0,r5),r4
        or      r4,r2
        tst     r2,r2
        bf      phit
        add     #2,r13              ; 何もしないパート 2 つ: 数え直さずに次へ
        add     r6,r5
        dt      r1
        bf/s    ppair
        add     r6,r14
plast:  cmp/ge  r9,r13              ; 残りが 1 つ (奇数) のとき
        bt      pdone
        mov.w   @(r0,r14),r2
        tst     r2,r2
        bf      pact
        add     #1,r13
        bra     pdone
        add     r3,r14
phit:   mov.w   @(r0,r14),r2        ; 1 つ目を読み直す
        tst     r2,r2
        bf      pact
        add     #1,r13              ; 1 つ目は何もしない: 2 つ目へ
        add     r3,r14
pact:
        jsr     @r11                ; ---- 元どおり: 切り替えを止めて読み直す
        nop
        mov.w   #0x39a,r0
        mov.w   @(r0,r14),r2
        tst     r2,r2
        bt      punl
        mov.l   #0xb92c,r3
        jsr     @r3
        mov     r14,r4
punl:   jsr     @r10
        nop
pnext:  mov.w   #0x450,r2           ; 何かしたパートの後は元どおり数え直す
        add     #1,r13
        mov.l   @r12,r3
        jsr     @r3
        add     r2,r14
        exts.w  r0,r0
        mov     r0,r9
        cmp/ge  r0,r13
        bf      ploop
pdone:  lds.l   @r15+,pr
        mov.l   @r15+,r9
        mov.l   @r15+,r10
        mov.l   @r15+,r11
        mov.l   @r15+,r12
        mov.l   @r15+,r13
        rts
        mov.l   @r15+,r14
        .pool

; ---- 4. パートのタイマーの 64 パートのループ (元の 0x21f786-0x21f7e4。入るとき r0 = パートの数、r12 = 何番目、r14 = パート)
timer:  mov     r0,r1               ; パートの数
        mov.w   #0x438,r0
        mov.w   #0x450,r2
        mov     r1,r7               ; 2026-12-19 (Build 0166): 何もしないパートは 2 つずつ見る (r7 = 残りの組、r5 = 次のパート)
        sub     r12,r7
        shlr    r7
        tst     r7,r7
        bt      tlast
        mov     r14,r5
        add     r2,r5
        mov     r2,r6
        add     r2,r6
tpair:  mov.b   @(r0,r14),r3
        mov.b   @(r0,r5),r4
        or      r4,r3
        tst     r3,r3
        bf      thit
        add     #2,r12              ; 何もしないパート 2 つ: 元は 1 つごとに数を返す関数を呼び直してから比べる
        add     r6,r5
        dt      r7
        bf/s    tpair
        add     r6,r14
tlast:  cmp/ge  r1,r12              ; 残りが 1 つ (奇数) のとき
        bt      tout
        mov.b   @(r0,r14),r3
        tst     r3,r3
        bf      tact
        add     #1,r12
        add     r2,r14
tout:   mov     r1,r0               ; 元の出口と同じく r0 = パートの数
        mov.l   #0x{texit:x},r3
        jmp     @r3
        nop
thit:   mov.b   @(r0,r14),r3        ; 1 つ目を読み直す
        tst     r3,r3
        bf      tact
        add     #1,r12              ; 1 つ目は何もしない: 2 つ目へ
        add     r2,r14
tact:   mov.w   #0x439,r0           ; 元の 0x21f78e-0x21f794
        mov.b   @(r0,r14),r3
        tst     r3,r3
        bt      ttail
        mov.l   #0x{tact:x},r3
        jmp     @r3
        nop
ttail:  mov.l   #0x{ttail:x},r3
        jmp     @r3
        nop
        .pool
"""


def _u32(img, a):
    return int.from_bytes(img[a - BASE:a - BASE + 4], 'big')


def _jump(at, target, reg=0):
    """at に「mov.l @(定数),rN / jmp @rN / nop (/ nop) / 定数」を置く (rN は入口で使っていない。既定は r0)。"""
    lit = ((at & ~3) + 4 + 4 + 3) & ~3          # 4 の倍数の番地で、命令 3 つの後ろ
    disp = (lit - ((at & ~3) + 4)) // 4
    code = bytes([0xd0 | reg, disp, 0x40 | reg, 0x2b, 0x00, 0x09])
    code += b'\x00\x09' * ((lit - at - len(code)) // 2)
    assert at + len(code) == lit
    return code + target.to_bytes(4, 'big')


# 2026-12-19 (Build 0164): ボイスのつなぎ 0x21f118 と部分コピー 0x2de600 をボイスのループに取り込む (SERVTIGHT_NO_VGLUE=1 で前の形)
VGLUE = not os.environ.get('SERVTIGHT_NO_VGLUE')
VGLUE_FN, VGLUE_END, VGLUE_RARE = 0x21f118, 0x21f2dc, 0x21f15c
VGLUE_SHA = '9dc98e448fa52e4e'             # 0x21f118-0x21f2dc (定数を含む、部分コピーへの差し替え済み)
PCOPY, PCOPY_END, PCOPY_SHA = 0x2de600, 0x2de6d4, '379f9fef58b72b73'
VGLUE_CALLS = {'f842': 0x21f1a8, 'b7ae': 0x21f1a4, 'b834': 0x21f2b4, 'dbe2': 0x21f2b8, 'b8f0': 0x21f2bc, 'e544': 0x21f2c0,
               'd448': 0x21f2c4, 'e05c': 0x21f2c8, 'e092': 0x21f2cc, 'f89e': 0x21f2d0, 'f99e': 0x21f2d4, 'f392': 0x21f2d8,
               'work': 0x21f2ac}


def build(img):
    code, labels = SA.assemble(ORG, voice_source(img))
    assert ORG + len(code) <= LIMIT, hex(ORG + len(code))
    return code, labels


def voice_source(img):
    """本体 (ボイスのループ + 枠の「次へ」・パート・タイマー) の文。tcbmove が熱い所を内蔵 RAM 用に切り出すのにも使う (2026-12-19)"""
    v = {k: _u32(img, a) for k, a in VOICE_LITERALS.items()}
    kw = dict(other=v['other'], voicefn=v['voice'], f7dc=v['f7dc'], epilogue=SLOT_EPILOGUE,
              slotstub=_u32(img, SLOT_STUB_LITERAL), texit=TIMER_EXIT, tact=TIMER_ACT, ttail=TIMER_TAIL)
    if VGLUE:
        import hashlib
        assert v['voice'] == VGLUE_FN, hex(v['voice'])
        assert hashlib.sha1(img[VGLUE_FN - BASE:VGLUE_END - BASE]).hexdigest()[:16] == VGLUE_SHA, 'voice glue'
        assert _u32(img, 0x21f2b0) == PCOPY, 'partcopy'
        assert hashlib.sha1(img[PCOPY - BASE:PCOPY_END - BASE]).hexdigest()[:16] == PCOPY_SHA, 'partcopy body'
        kw.update({k: _u32(img, a) for k, a in VGLUE_CALLS.items()}, rare=VGLUE_RARE)
        src = (SRC_VOICE_NEW + SRC).format(**kw)
    else:
        src = (SRC_VOICE_OLD + SRC).format(**kw)
    return src


# 2026-12-19 (Build 0165): 枠のループ 0x21f588 をまるごと作り直す (SERVTIGHT_NO_SLOT2=1 で前の形 = 2 の「次へ」だけ)
SLOT2 = not os.environ.get('SERVTIGHT_NO_SLOT2')
SLOT2_ORG, SLOT2_LIMIT = 0x2d1c00, 0x2d2000   # 空きフラッシュ (bitmapfx の QSTUB 0x2d1800-0x2d1a24 の後ろ)
SLOT2_CALLER = 0x21f740                    # 1 巡の枠 0x21f65c が枠のループを呼ぶ定数
SLOT2_FN = 0x21f588
SLOT2_SHA = 'c1a67919ec144865'             # 0x21f5b6-0x21f62a と定数 0x21f640-0x21f65c
SKIP_SHA = 'ebac584581f64b6f'              # slotskip 0x2de700-0x2de778


def slot2_source(img):
    """枠のループの文 (確かめは build_slot2 で)"""
    kw = dict(slotbase=_u32(img, 0x21f648), copy68=_u32(img, 0x21f650), swork=_u32(img, 0x21f64c),
              c338=_u32(img, 0x21f654), c8e6=_u32(img, 0x21f658))
    return SRC_SLOT_NEW.format(**kw)


def build_slot2(img, org=None):
    """org: 組む番地 (既定は SLOT2_ORG。内蔵 RAM に置く試しでは RAM の番地、2026-12-19)"""
    import hashlib
    assert _u32(img, SLOT2_CALLER) == SLOT2_FN, hex(_u32(img, SLOT2_CALLER))
    assert hashlib.sha1(img[0x21f5b6 - BASE:0x21f62a - BASE] + img[0x21f640 - BASE:0x21f65c - BASE]).hexdigest()[:16] == SLOT2_SHA, 'slot body'
    assert _u32(img, SLOT_STUB_LITERAL) == 0x2de700, 'slotskip'
    assert hashlib.sha1(img[0x2de700 - BASE:0x2de778 - BASE]).hexdigest()[:16] == SKIP_SHA, 'slotskip body'
    assert img[0x21f592 - BASE:0x21f594 - BASE] == bytes.fromhex('d32d') and _u32(img, 0x21f648) == 0x10005c0
    org = org or SLOT2_ORG
    code, labels = SA.assemble(org, slot2_source(img))
    assert org != SLOT2_ORG or SLOT2_ORG + len(code) <= SLOT2_LIMIT, hex(SLOT2_ORG + len(code))
    return code, labels


def image_patches(img):
    """[(像の中の位置, バイト)]。img はほかの改造を当てた後の像。"""
    assert all(b == 0xff for b in img[ORG - BASE:LIMIT - BASE]), 'not free'
    # 元の命令であることを確かめる (ほかの改造が触っていないこと)
    assert img[VOICE_LOOP - BASE:VOICE_LOOP - BASE + 4] == bytes.fromhex('2fe62fd6'), 'voice loop'
    assert img[SLOT_NEXT - BASE:SLOT_NEXT - BASE + 10] == bytes.fromhex('7bff930a3e3c2bb88bb7'), 'slot next'
    assert img[SLOT_ENTRY_BRA - BASE:SLOT_ENTRY_BRA - BASE + 2] == bytes.fromhex('a046'), 'slot entry'
    code, lab = build(img)
    out = [(ORG - BASE, code)]
    out.append((VOICE_LOOP - BASE, _jump(VOICE_LOOP, lab['voice'])))
    if SLOT2:
        assert all(x == 0xff for x in img[SLOT2_ORG - BASE:SLOT2_LIMIT - BASE]), 'slot2 not free'
        code2, lab2 = build_slot2(img)
        out.append((SLOT2_ORG - BASE, code2))
        out.append((SLOT2_CALLER - BASE, lab2['slot'].to_bytes(4, 'big')))
    elif SLOT:
        out.append((SLOT_NEXT - BASE, _jump(SLOT_NEXT, lab['snext'])))
        disp = (SLOT_HEAD - (SLOT_ENTRY_BRA + 4)) // 2          # bra 0x21f5a4 (256 枠なので初めの tst は要らない)
        out.append((SLOT_ENTRY_BRA - BASE, (0xa000 | (disp & 0xfff)).to_bytes(2, 'big')))
    if TIMER:
        assert img[TIMER_HEAD - BASE:TIMER_HEAD - BASE + 10] == bytes.fromhex('903802ec22288923 9035'.replace(' ', '')), 'timer head'
        assert img[TIMER_TAIL - BASE:TIMER_TAIL - BASE + 16] == bytes.fromhex('7c01921463a2430b3e2c600f3c038bcf'), 'timer tail'
        out.append((TIMER_HEAD - BASE, _jump(TIMER_HEAD, lab['timer'], reg=3)))
    hits = [a for a in PART_LITERALS if _u32(img, a) == PART_LOOP]
    assert len(hits) == 1, hits
    out.append((hits[0] - BASE, lab['part'].to_bytes(4, 'big')))
    return out


if __name__ == '__main__':
    img = open(sys.argv[1], 'rb').read()
    for o, d in image_patches(img):
        print(f'{BASE + o:06x} {len(d):4d} B')
