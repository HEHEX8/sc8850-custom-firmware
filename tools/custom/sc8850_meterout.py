#!/usr/bin/env python3
"""パートのレベル・メーターと入力の止まりの数を USB で出す (改造ファーム、第 93 回。8850SEQ からの頼み)。

命令: モデル 0x45 (表示) への Roland DT1、番地 30 cc 00。USB のフラッシュの係の振り分けが渡す
(tools/custom/sc8850_usbflash.py、命令 14 / 15 は CMD へ跳ぶ)。返事と押し出しは F0 41 10 45 12 30 7F cc
... sum F7 として USB の Part A へ出る。その係の返事と同じやり方。
  30 0E 00 [n [m]] METER: 返事 30 7F 0E + マスク m のポートごとに 16 パートのレベル (0-127) (ビット 0 = A ... ビット 3 = D。
                 0 または省くと電源投入時は 4 つ全て: A01-A16、B01-B16、C01-C16、D01-D16)。n を付けると、MAIN の 25 ms の
                 メーターのタイマーの n 刻みごとに同じメッセージを押し出す (n = 2: 1 秒に 20 回、1: 40 回)。前の押し出しとレベルが
                 違うときだけ (同じ間は何も出ない。例えば無音)。n = 0 で止める。m は置いたまま。
  30 0F 00 [f]   COUNTS: 返事 30 7F 0F usb(5 セプテット) din(5 セプテット)。f を付けると、f != 0 なら次の刻みから
                 数が変わるたびに同じメッセージを押し出す (1 刻みに最大 1 回)。f = 0 で止める。
パートのレベルは、演奏の画面のメーターが出すもの (0x293cd2): 0x204e90 の強さ (パートの鳴っているボイスの
いちばん大きいもの: (voice +172 >> 2) * (voice +156 >> 2) >> 15、最大 32767)、>> 8、棒の表 0x28056c に通す
(128 項、0-127)。関数はその場に展開する (パートの表は 1 回だけ引き、何もしないパートは鍵をかけずに飛ばし、
連なりは RTOS の鍵でなく割り込みを止めてたどる): 1 通は 0x204e90 を 64 回呼んで約 30,000 ステート
(無音のパートで 414) かかっていたが、展開すると数パートが鳴っていて約 4,000。
押し出しは SCRX を飛ばす: 後ろのスイッチが USB なら、キュー 5 の出力のリングへじかに入れ、USB のタスクへ旗を 1 つ立てる
(Build 0065。tools/custom/sc8850_usbout.py が 1 度に送る): 64 パートの 1 通は、キュー 2 を通る 153,000 ステートでなく
約 80,000 (エミュ、軽い負荷)。1 回きりの返事は USB のフラッシュの係の経路 (キュー 2) を通る。
数 (32 ビット、電源投入から):
  usb  USB の入力のタスクの 5 ms の待ち: キュー 5 (USB MIDI、256 項) が満杯になると、タスクは USB サブ MCU から
       バイトを取るのを止め、5 ms ごとに試し直す (0x276440: リテラル 0x276338 を通るタイマーの呼び出し 0x2ed0(5)。
       0x276444 へ戻るときに数える)。そこでは何も失われない。数 x 5 ms = 入力が止まっていた時間。
  din  "MIDI Buff. Full" の知らせ (MAIN のリテラル 0x274988 を通る 0x289554(2)): DIN の入力のリングがあふれた (SCI0 か
       SCI1。純正のファームはリングを捨てて All Notes Off を送る)。続けて来たあふれは 1 回と数える。
コードは ORG (空きのプログラム・フラッシュ。tools/custom/sc8850_ringclear.py の実験は 0x2d7000- を使う)、DRAM は MV (純正の
ファームとどのモジュールでも空き。USB のフラッシュの係の 0x1063c00- より下。書き込み係のスタックがここへ伸びるのは
フラッシュを書く間だけで、そのときはほかに何も動かない)。印の語がなければ、変数は 0 から始める。
刻みの鉤 (hook) は MAIN の刻みのリテラル 0x2748dc (sc8850_meterfps.py のつなぎ) を奪い、そこにあったものへ跳び続ける。

    local/venv/bin/python tools/custom/sc8850_meterout.py      (prints this module's progpatch lines from the full set of mods)
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2d7400, 0x2d8000
CMD = ORG                                   # usbflash の振り分けがここへ跳ぶ (命令 14 と 15)
MV, MBUF, MLAST = 0x1063a80, 0x1063aa0, 0x1063b00   # 変数、押し出しのメッセージ (96 B)、前に押し出したレベル (64 B)
MAGIC = 0x4d54524f                          # 'MTRO'
TICK_LITERAL = 0x2748dc
WAIT_LITERAL, WAIT_FN, WAIT_RET = 0x276338, 0x2ed0, 0x276444
ALERT_LITERAL, ALERT_FN = 0x274988, 0x289554
LEVEL_FN, PART_TAB, BAR_TAB = 0x204e90, 0x28054c, 0x28056c
# 0x204e90 の部品: *(0x1000598) の関数が返すパートの表の基点、1 パート 1104 B、そのボイスの連なり (+596:
# 節、ボイスは +0、次の節は +16)、ボイスの 2 つのレベル (+172、+156) と節の次のボイス (+260)
PARTS_FN, PART_SIZE, PART_CHAIN, V_A, V_B, V_NEXT, SAT = 0x1000598, 1104, 596, 172, 156, 260, 0x3fffffff
PARSE, QPOST, SETFLAG, FLAGOBJ, FLAGBIT = 0x258b50, 0x25a846, 0x2942, 0xfffff154, 0x4000
QCOUNT, QTABLE, USB0_TCB, USB0_BIT = 0x1053344, 0x105334c, 0xfffff088, 0x1000   # キューの数 (語)、記述の表、USB0 の出力の旗

# MV: +0 印、+4 usb の待ち、+8 din の知らせ、+12 押し出しの周期 (バイト)、+13 残りの刻み、+14 数の押し出しのオン、+15 ポートのマスク、
#     +16 / +20 前に送った数
ENSURE = '''
            mov.l   #MV,r1
            mov.l   @r1,r2
            mov.l   #MAGIC,r3
            cmp/eq  r2,r3
            bt      {l}
            mov     #0,r2
            mov.l   r2,@(4,r1)
            mov.l   r2,@(8,r1)
            mov.l   r2,@(12,r1)
            mov.l   r2,@(16,r1)
            mov.l   r2,@(20,r1)
            mov     #15,r0
            mov.b   r0,@(15,r1)
            mov.l   r3,@r1
{l}:'''

SRC = '''
; ---- USB のフラッシュの係から (その枠: r4 = メッセージ、r10 = データ、r11 = チェックサムのバイト。H_SEND で終わる)
cmd:        {ENSURE_c}
            mov     r1,r14
            mov.b   @(6,r4),r0
            cmp/eq  #15,r0
            bt      c_cnt
            cmp/hs  r11,r10
            bt      c_m1
            mov.b   @r10,r0
            mov.b   r0,@(12,r14)
            mov     #1,r0
            mov.b   r0,@(13,r14)
            mov.l   #MLAST,r1           ; 次の押し出しは、中身が何でも出る
            mov     #-1,r0
            mov.b   r0,@r1
            mov     r10,r0
            add     #1,r0
            cmp/hs  r11,r0
            bt      c_m1
            mov.b   @(1,r10),r0
            and     #15,r0
            tst     r0,r0
            bf      c_mask
            mov     #15,r0
c_mask:     mov.b   r0,@(15,r14)
c_m1:       mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #14,r5
            bsr     fill
            nop
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
c_cnt:      cmp/hs  r11,r10
            bt      c_c1
            mov.b   @r10,r0
            mov.b   r0,@(14,r14)
c_c1:       mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #15,r5
            bsr     cfill
            nop
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
            .pool

; ---- USB の入力のタスクの 5 ms の試し直しのタイマーの呼び出し (リテラル 0x276338: そのタスクの 0x2ed0 の呼び出しすべて)
wait:       sts.l   pr,@-r15
            mov.l   @r15+,r0
            mov.l   #WAIT_RET,r1
            cmp/eq  r0,r1
            bf      w_go
            {ENSURE_w}
            mov.l   @(4,r1),r0
            add     #1,r0
            mov.l   r0,@(4,r1)
w_go:       mov.l   #WAIT_FN,r0
            jmp     @r0
            nop
            .pool

; ---- MAIN の状態の窓の呼び出し (リテラル 0x274988): 番号 2 = MIDI Buff. Full
alert:      mov     r4,r0
            cmp/eq  #2,r0
            bf      a_go
            {ENSURE_a}
            mov.l   @(8,r1),r0
            add     #1,r0
            mov.l   r0,@(8,r1)
a_go:       mov.l   #ALERT_FN,r0
            jmp     @r0
            nop
            .pool

; ---- MAIN の 25 ms のメーターの刻み (リテラル 0x2748dc)、その後に前の跳び先へ
tick:       sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov.l   r12,@-r15
            mov.l   r13,@-r15
            mov.l   r14,@-r15
            {ENSURE_t}
            mov     r1,r14
            mov.b   @(12,r14),r0
            tst     r0,r0
            bt      t_cnt
            mov.b   @(13,r14),r0
            add     #-1,r0
            cmp/pl  r0
            bt      t_keep
            mov.b   @(12,r14),r0
            mov.b   r0,@(13,r14)
            bsr     pmeter
            nop
            bra     t_cnt
            nop
t_keep:     mov.b   r0,@(13,r14)
t_cnt:      mov.b   @(14,r14),r0
            tst     r0,r0
            bt      t_out
            mov.l   @(4,r14),r0
            mov.l   @(16,r14),r1
            cmp/eq  r0,r1
            bf      t_rep
            mov.l   @(8,r14),r0
            mov.l   @(20,r14),r1
            cmp/eq  r0,r1
            bt      t_out
t_rep:      bsr     pcount
            nop
t_out:      mov.l   @r15+,r14
            mov.l   @r15+,r13
            mov.l   @r15+,r12
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            mov.l   #CHAIN,r0
            jmp     @r0
            nop
            .pool

; ---- MAIN からの押し出し (r14 = MV)、MBUF に
pmeter:     sts.l   pr,@-r15
            mov.l   #MBUF,r13
            bsr     hdr
            mov     #14,r5
            bsr     fill
            nop
            mov.l   #MBUF,r1            ; 前の押し出しから変わらない: 何も出さない
            add     #8,r1
            mov.l   #MLAST,r2
            mov     #0,r6
pm_cmp:     cmp/hs  r13,r1
            bt      pm_end
            mov.b   @r1+,r0
            mov.b   @r2,r5
            cmp/eq  r0,r5
            bt      pm_same
            mov     #1,r6
            mov.b   r0,@r2
pm_same:    bra     pm_cmp
            add     #1,r2
pm_end:     tst     r6,r6
            bt      pm_out
            bsr     msend
            nop
pm_out:     lds.l   @r15+,pr
            rts
            nop
pcount:     sts.l   pr,@-r15
            mov.l   #MBUF,r13
            bsr     hdr
            mov     #15,r5
            bsr     cfill
            nop
            bsr     msend
            nop
            lds.l   @r15+,pr
            rts
            nop

; ---- r13 = MBUF、r5 = 命令: r13 に F0 41 10 45 12 30 7F cc、r13 を進める
hdr:        mov     #-16,r0
            mov.b   r0,@r13
            mov     #0x41,r0
            mov.b   r0,@(1,r13)
            mov     #0x10,r0
            mov.b   r0,@(2,r13)
            mov     #0x45,r0
            mov.b   r0,@(3,r13)
            mov     #0x12,r0
            mov.b   r0,@(4,r13)
            mov     #0x30,r0
            mov.b   r0,@(5,r13)
            mov     #0x7f,r0
            mov.b   r0,@(6,r13)
            mov     r5,r0
            mov.b   r0,@(7,r13)
            rts
            add     #8,r13

; ---- マスク (MV +15) のポートのレベルを r13 に (進める)、r14 = MV。r11-r14 を保つ。0x204e90 を展開: パートの表の基点は 1 回、ボイスの
;      連なりのないパートはすぐ 0、連なりは割り込みを止めてたどる (純正の関数は RTOS で鍵をかける)
fill:       sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov.l   r12,@-r15
            mov.l   #PARTS_FN,r0
            mov.l   @r0,r0
            jsr     @r0
            nop
            mov     r0,r12
            mov.b   @(15,r14),r0
            mov     r0,r11              ; まだ見るポート、ビット 0 = このポート
            mov     #0,r8
fl:         mov     r8,r0
            and     #15,r0
            tst     r0,r0
            bf      fl_in
            mov     r11,r0              ; ポートの最初のパート: ビットがオフならポートを飛ばす
            shlr    r11
            tst     #1,r0
            bf      fl_in
            add     #16,r8
            mov     r8,r0
            cmp/eq  #64,r0
            bf      fl
            bra     fl_done
            nop
fl_in:      mov     r8,r0
            and     #15,r0
            shll    r0
            mov.l   #PART_TAB,r1
            mov.w   @(r0,r1),r2
            mov     r8,r0
            and     #0x30,r0
            add     r0,r2
            mov.w   #PART_SIZE,r1
            mulu.w  r1,r2
            sts     macl,r2
            add     r12,r2
            mov.w   #PART_CHAIN,r0
            mov.l   @(r0,r2),r6
            mov     #0,r9
            tst     r6,r6
            bt      fl_lv
            stc     sr,r10
            mov     r10,r0
            or      #0xf0,r0
            ldc     r0,sr
            mov.l   #SAT,r7
fn:         mov.l   @r6,r4
            tst     r4,r4
            bt      fnx
fv:         mov.w   #V_A,r0
            mov.l   @(r0,r4),r3
            shlr2   r3
            mov.w   #V_B,r0
            mov.l   @(r0,r4),r5
            shlr2   r5
            mul.l   r5,r3
            sts     macl,r5
            cmp/hs  r7,r5
            bt      fsat
            cmp/hs  r5,r9
            bt      fv2
            mov     r5,r9
fv2:        mov.w   #V_NEXT,r0
            mov.l   @(r0,r4),r4
            tst     r4,r4
            bf      fv
fnx:        mov.l   @(16,r6),r6
            tst     r6,r6
            bf      fn
            ldc     r10,sr
            shlr16  r9                  ; >> 15 (強さ)、>> 8 (棒の表の番号)
            shlr2   r9
            shlr2   r9
            shlr2   r9
            bra     fl_lv
            shlr    r9
fsat:       ldc     r10,sr
            mov     #127,r9             ; 32767 >> 8
fl_lv:      mov     r9,r0
            mov.l   #BAR_TAB,r1
            mov.b   @(r0,r1),r0
            mov.b   r0,@r13
            add     #1,r13
            add     #1,r8
            mov     r8,r0
            cmp/eq  #64,r0
            bf      fl
fl_done:    mov.l   @r15+,r12
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool

; ---- 数を r13 に (r14 = MV)、それを前に送ったものとする
cfill:      sts.l   pr,@-r15
            mov.l   @(4,r14),r0
            mov.l   r0,@(16,r14)
            bsr     p7
            mov     #5,r1
            mov.l   @(8,r14),r0
            mov.l   r0,@(20,r14)
            bsr     p7
            mov     #5,r1
            lds.l   @r15+,pr
            rts
            nop
; r0 = 値、r1 = セプテットの数: r13 に書き (上位から)、r13 を進める。r0-r3 を使う
p7:         add     r1,r13
            mov     r13,r3
p7l:        mov     r0,r2
            and     #0x7f,r0
            add     #-1,r3
            mov.b   r0,@r3
            mov     r2,r0
            shlr2   r0
            shlr2   r0
            shlr2   r0
            shlr    r0
            dt      r1
            bf      p7l
            rts
            nop

; ---- r13 = MBUF のメッセージの終わり: チェックサム、F7、その後に USB-MIDI の SysEx のパケット (CIN 4、最後は 5 / 6 / 7、ケーブル 0)
;      をここで作る。USB のキューがあれば (キュー 6 個: 後ろのスイッチが USB)、キュー 5 の出力のリングへじかに入れる。全部
;      入れるか全く入れないか (できるかぎり: 空きが 32 項より少ないリングでは押し出しを捨てる)、USB0 の旗 0x1000 を
;      1 回立てるので、USB のタスクが 1 度に送る (tools/custom/sc8850_usbout.py)。そうでなければ (後ろのスイッチが MIDI)
;      純正の送り手と同じく出力のキュー 2 へ行く。投函のたびに前後で割り込みを止める。r14 を保つ。
msend:      sts.l   pr,@-r15
            mov.l   #MBUF,r1
            mov     r1,r2
            add     #5,r2
            mov     #0,r3
ms_sum:     cmp/hs  r13,r2
            bt      ms_end
            mov.b   @r2+,r0
            bra     ms_sum
            add     r0,r3
ms_end:     neg     r3,r0
            and     #0x7f,r0
            mov.b   r0,@r13
            mov     #-9,r0
            mov.b   r0,@(1,r13)
            add     #2,r13
            mov     #0,r8               ; r8 = キュー 5 の記述、または 0: キュー 2 を通る
            mov.l   #QCOUNT,r1
            mov.w   @r1,r0
            cmp/eq  #6,r0
            bf      ms_go
            mov.l   #QTABLE,r1
            mov.l   @r1,r8
            mov.w   #520,r0             ; 5 x 104
            add     r0,r8
            mov.w   @(16,r8),r0         ; 空き = 読み - 書き - 1 (大きさで剰余)
            extu.w  r0,r1
            mov.w   @(18,r8),r0
            extu.w  r0,r2
            mov.w   @(20,r8),r0
            extu.w  r0,r3
            sub     r2,r1
            add     #-1,r1
            cmp/pz  r1
            bt      ms_free
            add     r3,r1
ms_free:    mov     #32,r0
            cmp/ge  r0,r1
            bt      ms_go
            lds.l   @r15+,pr            ; 余地なし: この押し出しは捨てる
            rts
            nop
ms_go:      mov.l   #MBUF,r9
ms_l:       mov     r13,r11
            sub     r9,r11
            mov     #3,r0
            cmp/gt  r0,r11
            bf      ms_last
            mov     #3,r11
            bsr     pk
            mov     #4,r4
            bra     ms_l
            nop
ms_last:    mov     r11,r4
            bsr     pk
            add     #4,r4
            tst     r8,r8
            bt      ms_scrx
            mov.l   #USB0_TCB,r4
            mov.w   #USB0_BIT,r5
            bra     ms_flag
            nop
ms_scrx:    mov.l   #FLAGOBJ,r4
            mov.w   #FLAGBIT,r5
ms_flag:    mov.l   #SETFLAG,r0
            jsr     @r0
            nop
            lds.l   @r15+,pr
            rts
            nop
; r4 = CIN、r11 = r9 からのバイト数 (1-3) (進める): パケットを、キュー 5 の出力のリング (r8) かキュー 2 へ。r10、r11 を使う
pk:         mov     #3,r1
pk_l:       shll8   r4
            tst     r11,r11
            bt      pk_n
            mov.b   @r9+,r0
            extu.b  r0,r0
            or      r0,r4
            add     #-1,r11
pk_n:       dt      r1
            bf      pk_l
            stc     sr,r10
            mov     r10,r0
            or      #0xf0,r0
            ldc     r0,sr
            tst     r8,r8
            bt      pk_q2
            mov.w   @(18,r8),r0         ; 出力のリング: バッファー +12、書き +18、大きさ +20 (USB のタスクは +16 を読む)
            extu.w  r0,r0
            mov     r0,r2
            shll2   r0
            mov.l   @(12,r8),r1
            mov.l   r4,@(r0,r1)
            add     #1,r2
            mov.w   @(20,r8),r0
            extu.w  r0,r0
            cmp/eq  r0,r2
            bf      pk_w
            mov     #0,r2
pk_w:       mov     r2,r0
            mov.w   r0,@(18,r8)
            rts
            ldc     r10,sr
pk_q2:      sts.l   pr,@-r15
            mov.l   #QPOST,r0
            jsr     @r0
            mov     #2,r5
            ldc     r10,sr
            lds.l   @r15+,pr
            rts
            nop
            .pool
'''


def source(names):
    text = SRC
    for tag in ('c', 'w', 'a', 't'):
        text = text.replace('{ENSURE_%s}' % tag, ENSURE.format(l='ens_' + tag))
    names = dict(globals(), **names)
    return re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(names[m.group(1)]), text)


def build(chain, h_rbeg, h_send):
    code, labels = SA.assemble(ORG, source(dict(CHAIN=chain, H_RBEG=h_rbeg, H_SEND=h_send)))
    assert labels['cmd'] == CMD and ORG + len(code) <= LIMIT
    return code, labels


def image_patches(img, romdump=False):
    """img: ほかの改造をすべて当てた像 (MAIN の刻みのリテラルはもうメーターの頻度の
    つなぎを指している)。(ずれ, バイト) の組を返す。刻みのリテラルの組は、そこにすでにある組を置き換える。
    romdump: 振り分けに命令 16 (ROM の吸い出し) が入っているか。入ると振り分けのラベル (rbeg・send) が 16 バイト
    後ろへずれるので、像と同じ形で組んだラベルを使う (Build 0079 はずれた番地を呼び、30 0E / 30 0F で固まった)。"""
    import sc8850_usbflash as UFL
    rd32 = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
    chain = rd32(TICK_LITERAL)
    assert rd32(WAIT_LITERAL) == WAIT_FN and rd32(ALERT_LITERAL) == ALERT_FN, 'hooked literals moved'
    assert chain != ORG, 'already applied'
    hcode, hl = UFL.build(False, romdump)
    assert img[UFL.ORG - BASE:UFL.ORG - BASE + len(hcode)] == hcode, 'usbflash の振り分けが像と違う (romdump の指定?)'
    code, labels = build(chain, hl['rbeg'], hl['send'])
    assert all(b == 0xff for b in img[ORG - BASE:ORG - BASE + len(code)]), 'meterout area not free'
    return [(ORG - BASE, code)] + [(lit - BASE, labels[name].to_bytes(4, 'big'))
                                   for lit, name in ((TICK_LITERAL, 'tick'), (WAIT_LITERAL, 'wait'), (ALERT_LITERAL, 'alert'))]


if __name__ == '__main__':
    import sc8850_fastparam as FP
    import sc8850_mods as MODS
    for a, d in MODS.patches(FP.rom()):
        if ORG <= a < LIMIT or a in (TICK_LITERAL, WAIT_LITERAL, ALERT_LITERAL):
            for k in range(0, len(d), 64):
                print(f'progpatch {a - BASE + k:x} ' + ' '.join(f'{b:02x}' for b in d[k:k + 64]))
