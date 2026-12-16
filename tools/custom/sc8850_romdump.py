#!/usr/bin/env python3
"""ROM の吸い出し (ROM 吸い出し版のファームだけに入れる): USB の表示 SysEx 30 10 00 で、CPU のバスの ROM (内蔵ブート ROM、
データ ROM) と XP の波形 ROM を読み、USB へそのまま流す。プログラム ROM (このファーム自身) は純正アップデーターにあるので対象外
(バスの読み出しなら読めるが、道具は読まない)。

命令 (tools/custom/sc8850_usbflash.py の振り分けの 16 番、数は 7 ビットずつ上位から):
  30 10 00 src a(5) n(4) [d(2)]
    src 0: CPU のバス。a = 先頭の番地、メッセージ i は a + 256 i からの 256 B
    src 1 / 2: XP0 / XP1 の波形 ROM の窓。a = バンク << 10 | ページ。メッセージ i はページ (a & 0x3ff) + i / 4 の
               1 KiB のうち (i % 4) x 256 B から。1 語ごとに窓 0x3c00 + 位置を読み (ROM の読み出しが始まる)、d 回の待ちの
               あと読み戻し 0x3910 を読む (下位バイトを先に置く = エミュの波形の像と同じ並び)。d の既定は DELAY
    n: 256 B のメッセージの数
  返事 (純正の出力の待ち行列を通さず、USB のサブ MCU の郵便箱へ直接。ケーブル 0 = Part A):
    F0 41 10 45 12 30 7F 10 src a(5) i(4) data(293) s(5) sum F7 a: 頼まれた a のまま (遅れて届いた前の依頼の返事と見分ける)、
                                                                 データ: 256 B を 7 B ずつ詰めたもの (usbflash の STORE と同じ形)、
                                                                 s = 256 B の和 (32 ビット)、sum = Roland の検査和
    F0 41 10 45 12 30 7F 10 7F k(4) e sum F7                     終わり: 送ったメッセージの数 k、e = 0 正常 / 1 郵便箱が空かない
  命令の間は割り込みを 15 まで止める (音は止まる、吸い出し専用のファームのため)。郵便箱 (0x540001 の bit 1 = IBF) が
  TIMEOUT 回読んでも空かなければ打ち切る (USB の相手がいないときに止まり続けない)。読み終えたら XP のバンクとページを 0 に戻す
  (純正は起動から書かない、エミュで確認)。

波形 ROM の窓 (0x3920 ページ、0x3922 バンク、0x3c00-0x3fff、読み戻し 0x3910) はエミュの XP の模型 (JV 系のファームの使い方から)。
純正の SC-8850 のファームは使わない。16 ビットの ROM 8 個 (各 4 MiB)。実機 (2026-10-18) はバンク = 個 << 4 | MiB
(下位 2 ビット、その上の 2 ビットは無視)、エミュの模型は個 << 4 | MiB << 2 (apertureBankShift 2) で違う。読み戻しまでの待ちは 0 でよい。

DRAM: usbflash の STAGE の末尾 (書き換えの記録とは同時に使わない) RAW 0x1076000 (256 B)、通の入れ物 A 0x1076100 / B 0x1076240、終わりの通 0x1076380、変数 DV 0x1076400。
速さ (2026-10-18): 次の通を作る仕事を、サブ MCU が 1 バイト受け取るのを待つ間に 1 こまずつ進める (エミュで 1 通 4.4〜5.1 ms → 下記)。
フラッシュ: DUMP_CMD (0x2d2600-、Build 0069 の像で空き)。

    local/venv/bin/python tools/custom/sc8850_romdump.py      (progpatch の行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_usbflash as UF  # noqa: E402

BASE = 0x200000
ORG = UF.DUMP_CMD
LIMIT = 0x2d3c00
CMD = 16
RAW, RAW_END = 0x1076000, 0x1076100                 # 読んだ 256 B
BUF_A, BUF_B = 0x1076100, 0x1076240                 # 送る通を交互に作る入れ物 (318 B ずつ)
BUFSUM = BUF_A + BUF_B
MSG = 0x1076380                                     # 終わりの通
DV = 0x1076400      # +0 i、+4 a、+8 n、+12 d、+16 src、+20 e、+28 作る段、+36 詰めた先の頭、+56 見出しの和、+24 SR、+32 送っている入れ物
XP0, XP1 = 0xa00000, 0xa80000
MBOX = 0x540000
DELAY = 0
TIMEOUT = 0x40000
MSGLEN = 318                                        # 18 + 293 + 5 + 1 + 1

SRC = '''
; 入口: r4 = メッセージ (F0 から)、r10 = データ、r11 = 検査和の位置。スタックは振り分けが積んだまま、H_OUT で戻る
; 速くする形 (2026-10-18): 通を 2 つの入れ物に交互に作り、1 バイト郵便箱に書くたびに次の通の仕事を 1 こま進める
; (サブ MCU が 1 バイト受け取るのに約 170 ステートかかる間に、作る時間を隠す)。こまの状態はレジスターに置く:
;   読み出し: r10 読む先、r11 RAW へ書く先、r12 読み戻しの番地 (波形)
;   詰める: r10 RAW から読む先、r11 書く先、r12 上位ビットの置き場、r3 組の残り、r8 上位ビットを集める、r7 256 B の和、r4 Roland の和
;   送る: r1 送る先、r5 残り、r14 パケットの残り、r6 書くバイト、r2 郵便箱、r13 待ちの回数 (こまの中では使い捨て)
dump:       mov     r11,r0
            sub     r10,r0
            mov     #10,r1
            cmp/ge  r1,r0
            bt      d_args
            bra     d_exit
            nop
d_args:     mov.l   #DV,r9
            mov.b   @r10+,r0
            mov.l   r0,@(16,r9)
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #5,r1
            mov.l   r0,@(4,r9)
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #4,r1
            mov.l   r0,@(8,r9)
            mov     #DELAY,r0
            mov.l   r0,@(12,r9)
            cmp/hs  r11,r10
            bt      d_go
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #2,r1
            mov.l   r0,@(12,r9)
d_go:       mov     #0,r0
            mov.l   r0,@r9
            mov.l   r0,@(20,r9)
            stc     sr,r0
            mov.l   r0,@(24,r9)
            or      #0xf0,r0
            ldc     r0,sr
            mov     #0,r0               ; 最初の通は待たずに作る
            mov.l   #BUF_A,r1
            bsr     p_start
            nop
d_s0:       bsr     work
            nop
            mov.l   @(28,r9),r0
            cmp/eq  #4,r0
            bf      d_s0
            mov.l   #BUF_A,r0
            mov.l   r0,@(32,r9)
d_loop:     mov.l   @r9,r0
            mov.l   @(8,r9),r1
            cmp/hs  r1,r0
            bt      d_done
            add     #1,r0
            cmp/hs  r1,r0
            bt      d_last
            mov.l   @(32,r9),r2         ; 次の通をもう一方の入れ物に
            mov.l   #BUFSUM,r1
            sub     r2,r1
            bsr     p_start
            nop
            bra     d_tx
            nop
d_last:     mov     #4,r0
            mov.l   r0,@(28,r9)
d_tx:       mov.l   @(32,r9),r1
            mov.w   #MSGLEN,r5
            bsr     tx
            nop
            mov.l   @(20,r9),r0
            tst     r0,r0
            bf      d_done
d_fin:      mov.l   @(28,r9),r0         ; 送り終えても作り終えていなければ続ける
            cmp/eq  #4,r0
            bt      d_next
            bsr     work
            nop
            bra     d_fin
            nop
d_next:     mov.l   @(32,r9),r2
            mov.l   #BUFSUM,r1
            sub     r2,r1
            mov.l   r1,@(32,r9)
            mov.l   @r9,r0
            add     #1,r0
            bra     d_loop
            mov.l   r0,@r9
; 終わりの通: 7F k(4) e
d_done:     mov     #4,r0
            mov.l   r0,@(28,r9)
            bsr     header
            nop
            mov     #0x7f,r0
            mov.b   r0,@r2
            add     #1,r2
            mov.l   @r9,r0
            bsr     sept
            mov     #4,r3
            mov.l   @(20,r9),r0
            mov.b   r0,@r2
            add     #1,r2
            bsr     finish
            nop
            mov.l   #MSG,r1
            bsr     tx
            nop
            mov.l   @(16,r9),r0         ; XP の窓を 0 に戻す
            tst     r0,r0
            bt      d_sr
            mov.l   #XP0,r1
            cmp/eq  #1,r0
            bt      d_x
            mov.l   #XP1,r1
d_x:        mov.w   #0x3922,r2
            add     r1,r2
            mov     #0,r0
            mov.w   r0,@r2
            add     #-2,r2
            mov.w   r0,@r2
d_sr:       mov.l   @(24,r9),r0
            ldc     r0,sr
d_exit:     mov.l   #H_OUT,r0
            jmp     @r0
            nop
            .pool

; ---- 通 r0 を入れ物 r1 に作り始める: 見出し (F0 .. 10 src a(5) i(4)) を書き、読み出しの段の状態をレジスターに置く
p_start:    mov     r1,r2
            mov     r0,r5
            mov     #-16,r0
            mov.b   r0,@(0,r2)
            mov     #0x41,r0
            mov.b   r0,@(1,r2)
            mov     #0x10,r0
            mov.b   r0,@(2,r2)
            mov     #0x45,r0
            mov.b   r0,@(3,r2)
            mov     #0x12,r0
            mov.b   r0,@(4,r2)
            mov     #0x30,r0
            mov.b   r0,@(5,r2)
            mov     #0x7f,r0
            mov.b   r0,@(6,r2)
            mov     #16,r0
            mov.b   r0,@(7,r2)
            mov.l   @(16,r9),r0
            mov.b   r0,@(8,r2)
            mov.w   #0xbf,r4            ; Roland の和: 30 + 7F + 10 + src
            add     r0,r4
            mov.l   @(4,r9),r6
            mov     r2,r3
            add     #14,r3
            mov     #5,r7
ps_a:       mov     r6,r0
            and     #0x7f,r0
            add     #-1,r3
            mov.b   r0,@r3
            add     r0,r4
            shlr2   r6
            shlr2   r6
            shlr2   r6
            shlr    r6
            dt      r7
            bf      ps_a
            mov     r5,r6
            mov     r2,r3
            add     #18,r3
            mov     #4,r7
ps_i:       mov     r6,r0
            and     #0x7f,r0
            add     #-1,r3
            mov.b   r0,@r3
            add     r0,r4
            shlr2   r6
            shlr2   r6
            shlr2   r6
            shlr    r6
            dt      r7
            bf      ps_i
            mov.l   r4,@(56,r9)
            mov     r2,r0
            add     #18,r0
            mov.l   r0,@(36,r9)
            mov     #0,r0
            mov.l   r0,@(28,r9)
            mov.l   #RAW,r11
            mov.l   @(16,r9),r0
            tst     r0,r0
            bf      ps_w
            mov     r5,r10              ; バス: a + 256 i から
            shll8   r10
            mov.l   @(4,r9),r0
            rts
            add     r0,r10
ps_w:       mov.l   #XP0,r6
            cmp/eq  #1,r0
            bt      ps_x
            mov.l   #XP1,r6
ps_x:       mov.l   @(4,r9),r3
            mov     r3,r0
            shlr8   r0
            shlr2   r0
            mov.w   #0x3922,r7
            add     r6,r7
            mov.w   r0,@r7              ; バンク
            mov.w   #0x3ff,r0
            and     r0,r3
            mov     r5,r0
            shlr2   r0
            add     r0,r3
            mov.w   #0x3920,r7
            add     r6,r7
            mov.w   r3,@r7              ; ページ
            mov     r5,r0
            and     #3,r0
            shll8   r0
            mov.w   #0x3c00,r10
            add     r6,r10
            add     r0,r10              ; 窓の位置
            mov.w   #0x3910,r12
            rts
            add     r6,r12              ; 読み戻し
            .pool

; ---- 作る側の 1 こま (段 @28: 0 読み出し、2 詰める、3 終わり、4 済み)。r0 と r13 を使い捨てにする
work:       mov.l   @(28,r9),r0
            cmp/eq  #2,r0
            bt      w_pack
            cmp/eq  #0,r0
            bt      w_fill
            cmp/eq  #3,r0
            bt      w_tail
            rts
            nop
w_fill:     mov.l   @(16,r9),r0
            tst     r0,r0
            bf      w_fw
            mov.b   @r10+,r0            ; バスを 4 B
            mov.b   r0,@r11
            mov.b   @r10+,r0
            mov.b   r0,@(1,r11)
            mov.b   @r10+,r0
            mov.b   r0,@(2,r11)
            mov.b   @r10+,r0
            mov.b   r0,@(3,r11)
            bra     w_fchk
            add     #4,r11
w_fw:       mov.w   @r10+,r0            ; 波形を 2 語: 窓を読んで読み出しを始め、待って、読み戻し (下位バイトを先に)
            mov.l   @(12,r9),r13
            tst     r13,r13
            bt      w_f1
w_d1:       dt      r13
            bf      w_d1
w_f1:       mov.w   @r12,r0
            mov.b   r0,@r11
            shlr8   r0
            mov.b   r0,@(1,r11)
            mov.w   @r10+,r0
            mov.l   @(12,r9),r13
            tst     r13,r13
            bt      w_f2
w_d2:       dt      r13
            bf      w_d2
w_f2:       mov.w   @r12,r0
            mov.b   r0,@(2,r11)
            shlr8   r0
            mov.b   r0,@(3,r11)
            add     #4,r11
w_fchk:     mov.l   #RAW_END,r13
            cmp/eq  r13,r11
            bf      w_r
            mov     #2,r0               ; 読み終えた: 詰める段へ
            mov.l   r0,@(28,r9)
            mov.l   #RAW,r10
            mov.l   @(36,r9),r11
            mov     #0,r3
            mov     #0,r7
            mov.l   @(56,r9),r4
w_r:        rts
            nop
w_pack:     tst     r3,r3               ; 組の頭: 上位ビットの置き場を空ける
            bf      w_pb
            mov     r11,r12
            add     #1,r11
            mov     #0,r8
            mov.l   #RAW_END,r13
            sub     r10,r13
            mov     #7,r3
            cmp/hs  r3,r13
            bt      w_pb
            mov     r13,r3
w_pb:       mov.b   @r10+,r0            ; 1 B: 和、上位ビットを集め、下位 7 ビットを書く
            extu.b  r0,r0
            add     r0,r7
            mov     r0,r13
            and     #0x80,r0
            shlr    r8
            or      r0,r8
            mov     r13,r0
            and     #0x7f,r0
            mov.b   r0,@r11
            add     #1,r11
            add     r0,r4
            dt      r3
            bf      w_r
            mov     r8,r0               ; 組の終わり: 集めた上位ビット (組の大きさ n なら 8 - n だけ右へ)
            mov.l   #RAW_END,r13
            cmp/eq  r13,r10
            bt      w_last
            shlr    r0
            mov.b   r0,@r12
            rts
            add     r0,r4
w_last:     shlr2   r0
            shlr2   r0
            mov.b   r0,@r12
            add     r0,r4
            mov     #3,r0
            rts
            mov.l   r0,@(28,r9)
w_tail:     mov     r11,r12             ; 256 B の和 (5 個)、Roland の検査和、F7
            add     #5,r12
            mov     r12,r10
            mov     r7,r13
            mov     #5,r3
w_tl:       mov     r13,r0
            and     #0x7f,r0
            add     #-1,r10
            mov.b   r0,@r10
            add     r0,r4
            shlr2   r13
            shlr2   r13
            shlr2   r13
            shlr    r13
            dt      r3
            bf      w_tl
            neg     r4,r0
            and     #0x7f,r0
            mov.b   r0,@r12
            mov     #-9,r0
            mov.b   r0,@(1,r12)
            mov     #4,r0
            rts
            mov.l   r0,@(28,r9)
            .pool

; ---- r2 = MSG の見出しの後 (終わりの通に使う)
header:     mov.l   #MSG,r2
            mov     #-16,r0
            mov.b   r0,@(0,r2)
            mov     #65,r0
            mov.b   r0,@(1,r2)
            mov     #16,r0
            mov.b   r0,@(2,r2)
            mov     #69,r0
            mov.b   r0,@(3,r2)
            mov     #18,r0
            mov.b   r0,@(4,r2)
            mov     #48,r0
            mov.b   r0,@(5,r2)
            mov     #127,r0
            mov.b   r0,@(6,r2)
            mov     #16,r0
            mov.b   r0,@(7,r2)
            rts
            add     #8,r2

; ---- r0 の下位 7 x r3 ビットを上位から r2 へ (r2 は進む、r0 r1 r3 r6 を使う)
sept:       add     r3,r2
            mov     r2,r1
s_l:        mov     r0,r6
            and     #0x7f,r0
            add     #-1,r1
            mov.b   r0,@r1
            mov     r6,r0
            shlr2   r0
            shlr2   r0
            shlr2   r0
            shlr    r0
            dt      r3
            bf      s_l
            rts
            nop

; ---- r2 = データの終わり: 検査和と F7、r5 = 長さ
finish:     mov.l   #MSG,r1
            add     #5,r1
            mov     #0,r3
fi_s:       cmp/hs  r2,r1
            bt      fi_e
            mov.b   @r1+,r0
            bra     fi_s
            add     r0,r3
fi_e:       neg     r3,r0
            and     #0x7f,r0
            mov.b   r0,@r2
            mov     #-9,r0
            mov.b   r0,@(1,r2)
            add     #2,r2
            mov.l   #MSG,r0
            sub     r0,r2
            rts
            mov     r2,r5
            .pool

; ---- r1 の r5 B を USB-MIDI の SysEx パケット (ケーブル 0) で郵便箱へ。1 バイト書くたびに作る側を 1 こま進める。空かなければ e = 1
tx:         sts.l   pr,@-r15
            mov.l   #MBOX,r2
tx_p:       mov     #3,r0
            cmp/gt  r0,r5
            bt      tx_4
            mov     r5,r0
            bra     tx_c
            add     #4,r0               ; 残り 1 / 2 / 3 B で終わる: CIN 5 / 6 / 7
tx_4:       mov     #4,r0               ; CIN 4: 続く
tx_c:       mov     r0,r6
            mov     #4,r14
            bsr     tx_wait
            nop
            tst     r13,r13
            bt      tx_to
            mov     r6,r0
            bra     tx_more
            mov.b   r0,@(1,r2)          ; 最初のバイトは A0 = 1 で書く
tx_b:       bsr     tx_wait
            nop
            tst     r13,r13
            bt      tx_to
            mov     r6,r0
            mov.b   r0,@r2
tx_more:    mov.l   @(28,r9),r0         ; サブ MCU が受け取る間に 1 こま
            cmp/eq  #4,r0
            bt      tx_nw
            bsr     work
            nop
tx_nw:      dt      r14
            bt      tx_pe
            mov     #0,r6
            tst     r5,r5
            bt      tx_b
            mov.b   @r1+,r6
            bra     tx_b
            add     #-1,r5
tx_pe:      tst     r5,r5
            bf      tx_p
            lds.l   @r15+,pr
            rts
            nop
tx_to:      mov     #1,r0
            mov.l   r0,@(20,r9)
            lds.l   @r15+,pr
            rts
            nop
tx_wait:    mov.l   #TIMEOUT,r13        ; 郵便箱が空くまで (r13 = 0 なら空かなかった)
tw:         mov.b   @(1,r2),r0
            tst     #2,r0
            bt      tw_ok
            dt      r13
            bf      tw
tw_ok:      rts
            nop
            .pool
'''


# 速さ (2026-10-18): 本体は SH7016 の内蔵 RAM (1 命令 1 ステート) で動かす。0xfffff374-0xfffff88c は servram (tools/custom/sc8850_servram.py) が
# SERV / PRON の写しのコードを置いた場所 (データではない)。入口で割り込みを止めてから DRAM の SAVE へ退避して本体を写し、出口で元に戻す
# (吸い出しの間はタスクが動かないので、写しのコードは使われない)。SAVE は usbflash の STAGE の中 (書き換えの記録とは同時に使わない)。
RUN, RUN_END = 0xfffff374, 0xfffff88c
SAVE = 0x1077000
LOADER = """
; フラッシュの入口: 割り込みを止め、内蔵 RAM の servram の場所を SAVE へ退避し、本体を写して跳ぶ。r4 r10 r11 はそのまま渡す
ld:         stc     sr,r0
            mov.l   #DV,r1
            mov.l   r0,@(40,r1)
            or      #0xf0,r0
            ldc     r0,sr
            mov.l   #RUN,r1
            mov.l   #SAVE,r2
            mov.w   #LONGS,r3
ld_s:       mov.l   @r1+,r0
            mov.l   r0,@r2
            dt      r3
            bf/s    ld_s
            add     #4,r2
            mova    body,r0
            mov     r0,r1
            mov.l   #RUN,r2
            mov.w   #LONGS,r3
ld_c:       mov.l   @r1+,r0
            mov.l   r0,@r2
            dt      r3
            bf/s    ld_c
            add     #4,r2
            mov.l   #RUN,r0
            jmp     @r0
            nop
; 出口: 内蔵 RAM を元に戻し、割り込みを戻して振り分けへ
rest:       mov.l   #SAVE,r1
            mov.l   #RUN,r2
            mov.w   #LONGS,r3
ld_r:       mov.l   @r1+,r0
            mov.l   r0,@r2
            dt      r3
            bf/s    ld_r
            add     #4,r2
            mov.l   #DV,r1
            mov.l   @(40,r1),r0
            ldc     r0,sr
            mov.l   #H_OUT,r0
            jmp     @r0
            nop
            .pool
"""


def _loader(longs, h_out):
    src = UF.re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(dict(RUN=RUN, SAVE=SAVE, DV=DV, LONGS=longs, H_OUT=h_out)[m.group(1)]), LOADER)
    for pad in ('', '            nop\n'):          # 本体を 4 の倍数の番地に (mova のため)
        try:
            ld, ll = SA.assemble(ORG, src + pad + 'body:\n')
            if ll['body'] % 4 == 0 and ll['body'] == ORG + len(ld):
                return ld, ll
        except AssertionError:
            continue
    raise AssertionError('入口が組めない')


def body(labels, rest):
    """本体 (内蔵 RAM の RUN で動く)。出口は rest (フラッシュ) へ"""
    names = dict(globals(), H_OUT=rest, H_GET7=labels['get7'])
    src = UF.re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(names[m.group(1)]), SRC)
    c, l = SA.assemble(RUN, src)
    return c + b'\x00\x09' * ((-len(c)) % 4 // 2), l


def code(labels=None):
    """(フラッシュに置く機械語 = 入口・出口 + 本体, 本体のラベル)。labels は usbflash の振り分けのラベル (out, get7)"""
    if labels is None:
        labels = UF.build(False, True)[1]
    _, ll = _loader(0x7fff, labels['out'])              # 出口の番地は本体の長さによらない
    b, l = body(labels, ll['rest'])
    ld, ll2 = _loader(len(b) // 4, labels['out'])
    assert ll2['rest'] == ll['rest'] and RUN + len(b) <= RUN_END
    c = ld + b
    assert ORG + len(c) <= LIMIT
    return c, l


def image_patches(img=None, generic=False):
    """吸い出しの本体。振り分けの 16 番は usbflash.image_patches(..., romdump=True) が足す"""
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    c, _ = code(UF.build(generic, True)[1])
    assert all(b == 0xff for b in img[ORG - BASE:ORG - BASE + len(c)]), 'romdump area not free'
    return [(ORG - BASE, c)]


if __name__ == '__main__':
    for off, data in image_patches():
        for k in range(0, len(data), 64):
            print(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
