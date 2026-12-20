#!/usr/bin/env python3
"""SH での USB-MIDI の出力を安くする (第 94 回): 音源が USB のポートから送る USB-MIDI のパケット 1 つあたりのステートを減らす。
tools/custom/sc8850_usbfast.py の出力の側の対。

純正の道 (パケットごと。SCRX が待ち行列 2 から待ち行列 5 の出力のリングへ移したあと):
  USB0 のタスク 0x2761fc はフラグ 0x1000 で、0x25a8d8(buf, 5) でパケットを 1 つ自分のフレームへ取り (SP+20、取った時刻は
  SP+12)、0x275e7c(buf) を呼ぶ。これは IBF (0x540001 のビット 1) が 0 なら副 MCU の郵便受け (mailbox) へバイトを 1 つだけ書き
  (最初は 0x540001 (A0 = 1) へ、ほかは 0x540000 へ。状態 0x105cbd4 = 次のバイト、0-3)、4 つ目のあとに 1 を
  返す。バイトごとに: 郵便受けの割り込み (ゲートアレイの源 0、処理 0x275fde: R0-R7 + PR を退避、RTOS 0x29ec が
  USB0 の TCB 0xfffff088 のフラグ 0x1000 を立てる)、タスクの待ち 0x28c0 が戻り、また 0x275e7c を呼ぶ (準備ができていなければ
  SP+12 に対する 100 ms の確かめを通る)。USB0 のタスクと割り込みで 1 パケット約 2,400 ステート (エミュ)。
変えるもの (フラッシュ TX_STUB-、DRAM は使わない):
  TX   リテラル 0x2763f4 (0x275e7c。その 2 つの呼び出しだけが使う) -> 割り込みを段 7 まで止めた繰り返し (usbfast の
       吐き出しの繰り返しと同じ): IBF を最大 SPIN 回見てから、各バイトを 0x275e7c と同じように書く。
       4 つ目のバイトのあと一瞬だけ割り込みを開け、次のパケットを自分で待ち行列 5 の出力のリングから取り (0x25a8d8 を
       中に展開。取った時刻はタスクと同じく SP+12 へ書く) 続ける。最大 BUDGET パケットで 1 を返す
       (パケットのあとと同じく、準備よし)。
       待ち行列が空: 1 を返す。SPIN 回見ても IBF が立ったまま: 状態を保って 0 を返し、純正の道が
       次の割り込みで続ける (どのバイトのあととも同じ)。
  IRQ  処理のリテラル 0x275ef4 (0x275e04 がゲートアレイの源 0 に登録する) -> USB0 のフラグ
       0x1000 がもう待っていればすぐ戻る (RTOS を呼んでも何も変わらない)。そうでなければ純正の処理。
  SCRX 0x25a954 の受け手のフラグの呼び出し (リテラル 0x25aa00、usbfast の FLAG_STUB) -> SCRX のスタックの上では、待ち行列 5 の
       出力のリングへ移したパケットぶんの USB0 の 0x1000 は数えるだけ (バイト DEFER)。フラグは 16 個目で立てるか、数えたものが
       あれば SCRX の待ち 0x28c0 (リテラル 0x25a6c4) の前に立てる。すると USB のタスクは、パケットごとでなく、SCRX が一度に
       移した返事ごとに 1 回起きる。ほかのタスクからの知らせはすぐフラグを立てる。(第 95 回。)
実機では書き込みの約 170 ステート後に IBF が 0 になる (第 75 回、測った) ので、見回り (poll) が各バイトの割り込みと
タスクの切り替えを短い待ちに置き換える。

    local/venv/bin/python tools/custom/sc8850_usbout.py      (progpatch の行を出す)
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2d5300, 0x2d5600             # usbfast の stub (0x2d5000-0x2d5260) の後ろの空いたプログラムのフラッシュ
SPIN = 32                                   # バイトを割り込みに任せる前に IBF を見る回数
BUDGET = 32                                 # 1 回の呼び出しで送る最大のパケット数。そのあとタスクをまた待たせる
TX_LITERAL, STOCK_TX = 0x2763f4, 0x275e7c
IRQ_LITERAL, STOCK_IRQ = 0x275ef4, 0x275fde
MBI, STATE, MS, USB0_TCB, QTABLE = 0x540000, 0x105cbd4, 0xfffff004, 0xfffff088, 0x105334c
FLAG_LITERAL, SCRX_WAIT_LITERAL, SCRX_WAIT = 0x25aa00, 0x25a6c4, 0x28c0
SCRX_LO, SCRX_HI = 0x107f400, 0x107f600       # SCRX のスタック (タスクの表 0x201008 の項目 3。改造の部品が設定したとおり)
USB0_BIT, DEFER, DEFER_MAX = 0x1000, 0x1063b40, 16   # DEFER: USB0 のフラグのあと SCRX が移したパケット数 (1 バイト、DRAM の空き)

SRC = '''
; ---- 0x275e7c(r4 = USB0 のフレームの中のパケットのバッファー) の代わり: r0 = 1 で準備よし / 0 でバイトが割り込みを待つ
tx:         mov     #BUDGET,r3
tx_m:       mov.l   #MBI,r5
            mov.l   #STATE,r6
            stc     sr,r7
            mov     r7,r0
            or      #0x70,r0
            ldc     r0,sr
tx_b:       mov     #SPIN,r1
tx_w:       mov.b   @(1,r5),r0
            tst     #2,r0
            bt      tx_go
            dt      r1
            bf      tx_w
            ldc     r7,sr               ; IBF が立ったまま: 純正と同じく、ここから割り込みが続ける
            rts
            mov     #0,r0
tx_go:      mov.l   @r6,r0
            cmp/eq  #0,r0
            bf      tx_n
            mov.b   @r4,r0              ; 最初のバイトは A0 = 1 で
            mov.b   r0,@(1,r5)
            mov     #1,r0
            bra     tx_b
            mov.l   r0,@r6
tx_n:       mov     r0,r2
            mov.b   @(r0,r4),r0
            mov.b   r0,@r5
            add     #1,r2
            mov     r2,r0
            cmp/eq  #4,r0
            bt      tx_done
            bra     tx_b
            mov.l   r0,@r6
tx_done:    mov     #0,r0
            mov.l   r0,@r6
            ldc     r7,sr               ; パケットの間に、ほかの割り込みのための窓
            dt      r3
            bt      tx_empty
            mov.l   #QTABLE,r1          ; 待ち行列 5 の出力のリングから次のパケット (0x25a8d8 を展開): バッファー +12、
            mov.l   @r1,r1              ; 読み +16、書き +18、大きさ +20
            mov.w   #520,r0
            add     r0,r1
            stc     sr,r7
            mov     r7,r0
            or      #0x70,r0
            ldc     r0,sr
            mov.w   @(16,r1),r0
            extu.w  r0,r2
            mov.w   @(18,r1),r0
            extu.w  r0,r0
            cmp/eq  r0,r2
            bt      tx_ret
            mov     r2,r0
            shll2   r0
            mov.l   @(12,r1),r6
            mov.l   @(r0,r6),r0
            mov.l   r0,@r4
            add     #1,r2
            mov.w   @(20,r1),r0
            extu.w  r0,r0
            cmp/eq  r0,r2
            bf      tx_rd
            mov     #0,r2
tx_rd:      mov     r2,r0
            mov.w   r0,@(16,r1)
            mov.l   #MS,r1              ; 取った時刻。タスクの 100 ms の確かめ用 (SP+12 = バッファー - 8)
            mov.l   @r1,r1
            mov     r4,r2
            add     #-8,r2
            mov.l   r1,@r2
            mov.l   #STATE,r6
            bra     tx_b
            nop
tx_ret:     ldc     r7,sr
tx_empty:   rts
            mov     #1,r0
            .pool

; ---- ゲートアレイの源 0 (郵便受けがバイトを欲しがる): USB0 のフラグ 0x1000 がもう待っていれば何もしない
irq:        mov.l   r0,@-r15
            mov.l   r1,@-r15
            mov.l   #USB0_TCB,r1
            mov.w   @r1,r0
            shlr8   r0
            tst     #0x10,r0
            bt      irq_stock
            mov.l   @r15+,r1
            mov.l   @r15+,r0
            rte
            nop
irq_stock:  mov.l   @r15+,r1
            mov.l   #STOCK_IRQ,r0
            jmp     @r0
            mov.l   @r15+,r0
            .pool

; ---- 0x25a954 の受け手のフラグのための 0x2942 の代わり (リテラル 0x25aa00、usbfast の FLAG_STUB): SCRX が待ち行列 5 の
;      出力のリングへパケットを移しても (USB0、0x1000) 数えるだけ。フラグは DEFER_MAX 個のあとか、SCRX が
;      また待つとき (swait) に立てるので、USB のタスクは SCRX が一度に移したものに 1 回起きる
flg:        mov.l   #USB0_TCB,r0
            cmp/eq  r0,r4
            bf      fl_go
            mov.w   #USB0_BIT,r0
            cmp/eq  r0,r5
            bf      fl_go
            mov.l   #SCRX_LO,r0         ; SCRX のスタックの上でだけ (ほかのタスクの知らせはすぐフラグを立てる)
            cmp/hi  r0,r15
            bf      fl_go
            mov.l   #SCRX_HI,r0
            cmp/hs  r15,r0
            bf      fl_go
            mov.l   #DEFER,r1
            mov.b   @r1,r0
            add     #1,r0
            cmp/eq  #DEFER_MAX,r0
            bt      fl_now
            rts
            mov.b   r0,@r1
fl_now:     mov     #0,r0
            mov.b   r0,@r1
fl_go:      mov.l   #FLAG_FN,r0
            jmp     @r0
            nop
            .pool

; ---- SCRX の待ち 0x28c0(r4 = 0x7e00) (リテラル 0x25a6c4): 先に延ばしていた USB0 のフラグ
swait:      mov.l   #DEFER,r1
            mov.b   @r1,r0
            tst     r0,r0
            bt      sw_go
            mov     #0,r0
            mov.b   r0,@r1
            sts.l   pr,@-r15
            mov.l   r4,@-r15
            mov.l   #USB0_TCB,r4
            mov.w   #USB0_BIT,r5
            mov.l   #FLAG_FN,r0
            jsr     @r0
            nop
            mov.l   @r15+,r4
            lds.l   @r15+,pr
sw_go:      mov.l   #SCRX_WAIT,r0
            jmp     @r0
            nop
            .pool
'''


def build():
    names = globals()
    code, labels = SA.assemble(ORG, re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(names[m.group(1)]), SRC))
    assert ORG + len(code) <= LIMIT
    return code, labels


FLAG_FN = None       # この部品より前に 0x25a954 のフラグのリテラルが持つもの (usbfast の FLAG_STUB か 0x2942)


def image_patches(img=None):
    """img: usbfast を当てたもの (フラグのリテラルにその FLAG_STUB があり、ここからそれへつなぐ)。"""
    global FLAG_FN
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd32 = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
    assert rd32(TX_LITERAL) == STOCK_TX and rd32(IRQ_LITERAL) == STOCK_IRQ, '差し替えるリテラルの位置が変わっている'
    assert rd32(SCRX_WAIT_LITERAL) == SCRX_WAIT
    FLAG_FN = rd32(FLAG_LITERAL)
    assert FLAG_FN == 0x2942 or 0x2b4000 <= FLAG_FN < 0x2e0000, hex(FLAG_FN)
    code, labels = build()
    assert all(b == 0xff for b in img[ORG - BASE:ORG - BASE + len(code)]), 'usbout の置き場が空いていない'
    return [(ORG - BASE, code), (TX_LITERAL - BASE, labels['tx'].to_bytes(4, 'big')),
            (IRQ_LITERAL - BASE, labels['irq'].to_bytes(4, 'big')), (FLAG_LITERAL - BASE, labels['flg'].to_bytes(4, 'big')),
            (SCRX_WAIT_LITERAL - BASE, labels['swait'].to_bytes(4, 'big'))]


if __name__ == '__main__':
    import sc8850_fastparam as FP
    import sc8850_usbfast as UF
    img = bytearray(FP.rom())
    for off, data in UF.image_patches(bytes(img)):
        img[off:off + len(data)] = data
    for off, data in image_patches(bytes(img)):
        for k in range(0, len(data), 64):
            print(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
