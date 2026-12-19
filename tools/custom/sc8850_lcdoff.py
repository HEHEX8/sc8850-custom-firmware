#!/usr/bin/env python3
"""液晶の表示を止める (Build 0158、第 118 回、開発版だけ)。F1 と F4 を同時に押すと液晶が消え (バックライトはそのまま)、もう一度押すと戻る。

ユーザーの依頼 (2026-12-17): 「LCD の表示を完全にオフにする (バックライト以外) 機能をつけたい。SysEx じゃなくてボタン操作、F1 と F4 を同時押しすると
全消灯、再度押すと復旧」。目的は演奏の演算の余裕: 液晶の描画・メーター・液晶への転送は MAIN の仕事で、SERV (ボイスの見回り) と同じ優先度で
CPU を取り合う。全部止めると SERV の 1 巡が約 7 % 縮む (エミュ、local/analysis/serv_room/)。発音の経路 (USB0 → SCRX → ASGN → PRON) は
もともとこれより上なので変わらない。

消している間:
  - MAIN の 25 ms ごとの処理 (定数 0x2748dc の連なり。メーターの描画 sc8850_meterfps.py と画面への 50 ms ごとの通知 0x295238) を
    この stub から先へ進めない。8850SEQ 向けのメーターの出力 (sc8850_meterout.py) と液晶の動画の復号 (sc8850_bitmapfx.py) は前に
    つながっているので動き続ける。
  - 液晶への転送 (定数 0x2748c0、純正 0x274012 / 起動画面の stub) は、最初の 1 回だけ空の絵を送り、あとは何もしない。
  - パネルのキーは、押した事象を捨てる (見えない画面で設定が変わらないように)。離した事象はいつも通す (押したままの扱いを残さない)。
    消すときは、先に押した方 (F1 か F4) の押した事象だけは画面へ届く (同時押しは 2 つ目の押下で分かるため)。
戻すと、次の転送で表示用のバッファをそのまま送る (演奏画面の文字などは消している間も描かれている。メーターは次の 25 ms で描き直す)。

キー: 割り込み 0x274420 (ゲートアレイのキーのデータ 0x6c0043) が押されているキーの表 0x1000488 (番号 ss << 3 | pd のビット、1 = 押している) を
更新してから輪 0x1055774 に積み、MAIN が事象 4 で 0x274730 → 取り出し 0x274580 (定数 0x2747b8) で 1 つずつ取る。取り出しを包み、
押した事象 (+0 のバイト = 1) で表の F1 (ss 0 / pd 4 = 0x10) と F4 (ss 0 / pd 1 = 0x02) が両方押されていれば切り替える。

    local/venv/bin/python tools/custom/sc8850_lcdoff.py      (組んだ番地を出す)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2d0b00, 0x2d0f00          # 空きフラッシュ (speedup の 0x2d0a6f までの後ろ、pronfast の COPY2 0x2d0f00 の手前)
TICK_LITERAL = 0x2748dc                  # MAIN の 25 ms ごとの処理
FLUSH_LITERAL = 0x2748c0                 # MAIN の液晶への転送 (事象 2、起動時も)
GETKEY_LITERAL, ROM_GETKEY = 0x2747b8, 0x274580
KEYMAP = 0x1000488                       # 押されているキーの表 (バイト ss のビット 1 << pd)
COMBO = 0x12                             # F1 (0x10) と F4 (0x02)
FLAG, BLANKED = 0x107c040, 0x107c044     # DRAM (起動時に 0、sc8850_bitmapfx.py の QVARS の後ろ): 消しているか / 空の絵を送ったか
EVENT_WORD, POST_EVENT = 0xfffff220, 0x2942
DMA_PENDING, DMA_STATUS, DMA_START, SEND_BUF = 0x1055770, 0xffff86dc, 0x273fde, 0x10550b0

SRC = """
; ---- getkey: キーの取り出し 0x274580 を包む (C の呼び出し: r4 = 受け取る場所。0 = キーの事象、+0 のバイト 1 = 押した)
getkey: sts.l   pr,@-r15
        mov.l   r8,@-r15
        mov     r4,r8
gk_l:   mov.l   #NEXT_GETKEY,r0
        jsr     @r0
        mov     r8,r4
        mov     r0,r1
        exts.w  r1,r1
        tst     r1,r1
        bf      gk_ret              ; キーの事象でない: そのまま返す
        mov.b   @r8,r0
        cmp/eq  #1,r0
        bf      gk_ret0             ; 離した事象はいつも通す
        mov.l   #KEYMAP,r1
        mov.b   @r1,r2
        mov     #COMBO,r3
        and     r3,r2
        cmp/eq  r3,r2
        bf      gk_off
        mov.l   #FLAG,r1            ; F1 と F4 が両方押されている: 切り替えて、この押下は捨てる
        mov.l   @r1,r0
        xor     #1,r0
        mov.l   r0,@r1
        mov.l   #EVENT_WORD,r4      ; 液晶への転送を頼む (消す: 空の絵、戻す: 表示用のバッファ)
        mov     #2,r5
        mov.l   #POST_EVENT,r0
        jsr     @r0
        nop
        bra     gk_l
        nop
gk_off: mov.l   #FLAG,r1
        mov.l   @r1,r0
        tst     r0,r0
        bf      gk_l                ; 消している間の押下は捨てる
gk_ret0: mov    #0,r0
gk_ret: mov.l   @r15+,r8
        lds.l   @r15+,pr
        rts
        nop
        .pool

; ---- tick: MAIN の 25 ms ごとの処理。消している間はここで止める (メーターの描画と画面への通知)
tick:   mov.l   #FLAG,r1
        mov.l   @r1,r0
        tst     r0,r0
        bt      t_next
        rts
        nop
t_next: mov.l   #NEXT_TICK,r0
        jmp     @r0
        nop
        .pool

; ---- flush: 液晶への転送。消している間は最初の 1 回だけ空の絵を送る (純正 0x274012 と同じ手順で、元を 0 に)
flush:  mov.l   #FLAG,r1
        mov.l   @r1,r0
        tst     r0,r0
        bf      f_off
        mov     #0,r0
        mov.l   r0,@(4,r1)          ; 戻した: 次に消すときはまた空の絵を送る
        mov.l   #NEXT_FLUSH,r0
        jmp     @r0
        nop
f_off:  mov.l   @(4,r1),r0
        tst     r0,r0
        bt      f_blank
        rts
        nop
f_blank: mov.l  #0xffffff0f,r3
        stc     sr,r0
        and     r3,r0
        or      #0x70,r0
        ldc     r0,sr
        mov.l   #DMA_PENDING,r4
        mov.l   #DMA_STATUS,r0
        mov.l   @r0,r0
        tst     #2,r0
        bt      f_busy
        mov     #0,r7
        stc     sr,r0
        mov.w   r7,@r4
        and     r3,r0
        ldc     r0,sr
        mov     #1,r0
        mov.l   r0,@(4,r1)
        mov.l   #SEND_BUF,r5
        mov.l   #432,r6
        mov     #0,r2
f_z:    mov.l   r2,@r5
        dt      r6
        bf/s    f_z
        add     #4,r5
        mov.l   #DMA_START,r0
        jmp     @r0
        nop
f_busy: mov     #1,r2               ; 転送中: 終わったらもう一度呼ばれる (純正と同じ)
        stc     sr,r0
        mov.w   r2,@r4
        and     r3,r0
        ldc     r0,sr
        rts
        nop
        .pool
"""


def _src(env):
    import re
    g = dict(globals(), **env)
    return re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(g[m.group(1)]), SRC)


def build(next_tick, next_flush, next_getkey):
    code, labels = SA.assemble(ORG, _src(dict(NEXT_TICK=next_tick, NEXT_FLUSH=next_flush, NEXT_GETKEY=next_getkey)))
    assert ORG + len(code) <= LIMIT, hex(ORG + len(code))
    return code, labels


def image_patches(img):
    """img: ほかの改造を当てた後の像。3 つの定数の今の呼び先の前につなぐ。(offset, bytes) の組。"""
    rd = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
    nt, nf, ng = rd(TICK_LITERAL), rd(FLUSH_LITERAL), rd(GETKEY_LITERAL)
    for v in (nt, nf, ng):
        assert v < 0x2e0000, hex(v)
    assert ng == ROM_GETKEY, hex(ng)
    code, lab = build(nt, nf, ng)
    assert all(b == 0xff for b in img[ORG - BASE:ORG - BASE + len(code)]), 'lcdoff area not free'
    return [(ORG - BASE, code)] + [(lit - BASE, lab[n].to_bytes(4, 'big'))
                                   for lit, n in ((TICK_LITERAL, 'tick'), (FLUSH_LITERAL, 'flush'), (GETKEY_LITERAL, 'getkey'))]


if __name__ == '__main__':
    code, lab = build(0x295238, 0x274012, ROM_GETKEY)
    print(hex(ORG), hex(ORG + len(code)), {k: hex(v) for k, v in lab.items() if k in ('getkey', 'tick', 'flush')})
