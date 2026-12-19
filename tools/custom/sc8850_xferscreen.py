#!/usr/bin/env python3
"""USB の転送中・ROM の吸い出し中の画面 (2026-12-19、開発版だけ)。

USB の書き換え (sc8850_usbflash.py) の COMMIT の後は、書き込み部が内蔵 ROM の関数で画面を出す。その前の転送 (STORE を受けて DRAM に
預かる間) はファームがふだんどおり動いていて、液晶はフレームバッファーを DMA で送り続ける。そこで液晶への転送 (定数 0x2748c0) の前に
つなぎ、印 XMODE (usbflash の VARS+32) が立っている間は、フレームバッファーの代わりに画面の絵を DMA の入れ物へ写して送る
(sc8850_splash.py の起動画面と同じ手順)。
  XMODE 1 (転送): 書き換え中の画面 + 進み具合の棒 (受け取った記録の数 x 32 / 全体の数 ドット、書き込み部が 32〜64 を続ける)。
          usbflash の BEGIN が全体の数 (送り手が付ける) を受けたときに立てる。STORE のたびに時刻と再描画の印
  XMODE 3 (2026-12-19、Build 0177): 表示の SysEx のコマ。sc8850_bitmapfx.py の drain が出すたびに VIMG を作ってここを直に呼ぶ
          (MAIN の描き直しを待たない。MAIN の転送も、この間は VIMG を送るので古い合成で上書きされない)
  XMODE 2 (吸い出し): 吸い出しの画面 (節約: 棒なし)。usbflash が命令 16 を sc8850_romdump へ渡す前に立て、ここを直に呼んで出す
          (吸い出しの命令の間は割り込みが止まり、ファームの転送は動かない。止まっている間はミリ秒の数も進まない)
アイドルの処理 (定数 0x2208cc) の前にもつなぎ、最後の STORE / 吸い出しの命令から TIMEOUT_MS たったら印を下ろして再描画させる。

    (sc8850_mods.patches が、ほかの改造を当てた後の 2 つの定数の今の呼び先の前につなぐ)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_usbflash as UF  # noqa: E402
import sc8850_flashscreen as FS  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2b4200, 0x2b4400         # 空きフラッシュ (fastcopy 0x2b4000〜0x2b41bf の後ろ、xgkeep 0x2b5000 の前)
TX_IMG = 0x2b4400                       # 1728 バイト (〜0x2b4ac0)
DUMP_IMG = 0x2a1300                     # 1728 バイト (dcfix の FMT 0x2a1200〜 と NEW_INDEX 0x2a1d00 の間、純正・開発版・汎用版のどれも 0xff)
FLUSH_LITERAL, IDLE_LITERAL = 0x2748c0, 0x2208cc
DMA_START, DMA_PENDING, DMA_STATUS, SEND_BUF = 0x273fde, 0x1055770, 0xffff86dc, 0x10550b0
TICK, DIRTY = 0xfffff004, 0x105eeec
XMODE = UF.XMODE
TIMEOUT_MS = 3000
VIMG = 0x107a000                        # (2026-12-19) XMODE 3 の絵 (DMA の形 1728 B)。DRAM (usbflash の RAMCODE の範囲だが、書き込み部の後ろで、COMMIT の後は再起動する)
BAR_OFF = 44 * 27 + 48 // 6             # 棒の中身の左上 (DMA の入れ物、x 48 は 6 ドットのバイト 8 の bit 7)

SRC = '''
xflush:     mov.l   #XMODE,r1
            mov.l   @r1,r0
            tst     r0,r0
            bt      x_next
            cmp/eq  #3,r0               ; (2026-12-19) 3: 表示の SysEx のコマ (sc8850_bitmapfx.py の vpush が DMA の形で VIMG に置く)
            bf      x_tx
            mov.l   #VIMG,r6
            bra     x_img
            mov     #2,r7               ; r7 = 2: 表示の SysEx のコマ (確かめ・写し・開始を割り込みを止めたまま)
x_tx:       mov.l   #TX_IMG,r6
            cmp/eq  #1,r0
            movt    r7                  ; r7 = 1: 転送 (棒を描く)
            bt      x_img
            mov.l   #DUMP_IMG,r6
x_img:      mov.l   #0xffffff0f,r3      ; 純正の 0x274012 と同じ: 割り込みを止めて DMA の様子を見る
            stc     sr,r1               ; (2026-12-19、Build 0179) 呼ばれた時の SR を控える (XMODE 3 は割り込みを止めた中からも呼ばれる)
            stc     sr,r0
            and     r3,r0
            or      #0x70,r0
            ldc     r0,sr
            mov.l   #DMA_PENDING,r4
            mov.l   #DMA_STATUS,r0
            mov.l   @r0,r0
            tst     #2,r0
            bt      x_busy
            mov     r7,r0
            cmp/eq  #2,r0
            bt      x_vid
            mov     #0,r2
            stc     sr,r0
            mov.w   r2,@r4
            and     r3,r0
            ldc     r0,sr
            mov.l   #SEND_BUF,r5
            mov.w   #432,r2
x_cp:       mov.l   @r6+,r0
            mov.l   r0,@r5
            dt      r2
            bf/s    x_cp
            add     #4,r5
            tst     r7,r7
            bt      x_go
            mov.l   #UVARS,r1           ; 棒: 受け取った記録の数 x 32 / 全体の数 (32 まで)
            mov.l   @(4,r1),r3
            shll2   r3
            shll2   r3
            shll    r3
            mov.l   @(36,r1),r4
            mov     #0,r2
x_dv:       cmp/hs  r4,r3
            bf      x_dd
            sub     r4,r3
            bra     x_dv
            add     #1,r2
x_dd:       mov     #32,r0
            cmp/hi  r0,r2
            bf      x_cap
            mov     r0,r2
x_cap:      mov.l   #BARADDR,r5
            mov     #8,r6
x_row:      mov     r5,r4
            mov     #-128,r3
            extu.b  r3,r3
            mov     r2,r1
            tst     r1,r1
            bt      x_rn
x_px:       mov.b   @r4,r0
            or      r3,r0
            mov.b   r0,@r4
            shlr    r3
            mov     r3,r0
            cmp/eq  #2,r0               ; 6 ドット使ったら次のバイト
            bf      x_pn
            add     #1,r4
            mov     #-128,r3
            extu.b  r3,r3
x_pn:       dt      r1
            bf      x_px
x_rn:       add     #27,r5
            dt      r6
            bf      x_row
x_go:       mov.l   #DMA_START,r0
            jmp     @r0
            nop
x_vid:      mov     #0,r2               ; (2026-12-19) XMODE 3: 割り込みを止めたまま写して DMA を始める。MAIN の転送が写している途中に USB0 が
            mov.w   r2,@r4              ; 割り込んで DMA を始め、戻った MAIN がまた始め直すと、液晶への送りが途中で切れて古い行が残るため
            mov.l   #SEND_BUF,r5
            mov.w   #432,r2
x_vc:       mov.l   @r6+,r0
            mov.l   r0,@r5
            dt      r2
            bf/s    x_vc
            add     #4,r5
            mov.l   r1,@-r15            ; (Build 0179) 控えた SR は純正の DMA_START をまたいで残す
            sts.l   pr,@-r15
            mov.l   #DMA_START,r0
            jsr     @r0
            nop
            lds.l   @r15+,pr
            mov.l   @r15+,r1
            ldc     r1,sr               ; (Build 0179) 呼ばれた時の SR に戻す。純正のように禁止を 0 にすると、割り込みを止めた中から
            rts                         ; 呼ばれたとき (drain・USB の近道) に、そこで割り込みが全部許されて音の処理の状態が壊れていた
            nop
x_busy:     mov     #1,r2
            mov.w   r2,@r4
            ldc     r1,sr               ; (Build 0179) 同じく呼ばれた時の SR に戻す
            rts
            nop
x_next:     mov.l   #NEXT_FLUSH,r0
            jmp     @r0
            nop
            .pool

; ---- アイドルの処理の前 (r0〜r2 は使ってよい): 最後の受け取りから TIMEOUT_MS たったら印を下ろして再描画
xidle:      mov.l   #XMODE,r1
            mov.l   @r1,r0
            tst     r0,r0
            bt      i_next
            mov.l   #TICK,r2
            mov.l   @r2,r2
            mov.l   @(8,r1),r0
            sub     r0,r2
            mov.w   #TIMEOUT_MS,r0
            cmp/hs  r0,r2
            bf      i_next
            mov     #0,r0
            mov.l   r0,@r1
            mov.l   #DIRTY,r1
            mov     #1,r0
            mov.w   r0,@r1
i_next:     mov.l   #NEXT_IDLE,r0
            jmp     @r0
            nop
            .pool
'''


def build(next_flush, next_idle):
    names = dict(XMODE=XMODE, TX_IMG=TX_IMG, DUMP_IMG=DUMP_IMG, DMA_PENDING=DMA_PENDING, DMA_STATUS=DMA_STATUS,
                 SEND_BUF=SEND_BUF, UVARS=UF.VARS, BARADDR=SEND_BUF + BAR_OFF, DMA_START=DMA_START, NEXT_FLUSH=next_flush,
                 TICK=TICK, TIMEOUT_MS=TIMEOUT_MS, VIMG=VIMG, DIRTY=DIRTY, NEXT_IDLE=next_idle)
    import re
    src = re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(names[m.group(1)]), SRC)
    code, labels = SA.assemble(ORG, src)
    assert ORG + len(code) <= LIMIT and labels['xflush'] == ORG == UF.XS_FLUSH
    return code, labels


def image_patches(img):
    """img: ほかの改造を当てた後の像 (2 つの定数の今の呼び先の前につなぐ)"""
    rd = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')   # noqa: E731
    code, labels = build(rd(FLUSH_LITERAL), rd(IDLE_LITERAL))
    rom = open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    tx, dump = FS.to_dma(FS.screens(rom)[0]), FS.to_dma(FS.dump_screen(rom))
    out = [(ORG - BASE, code), (TX_IMG - BASE, tx), (DUMP_IMG - BASE, dump),
           (FLUSH_LITERAL - BASE, ORG.to_bytes(4, 'big')), (IDLE_LITERAL - BASE, labels['xidle'].to_bytes(4, 'big'))]
    for o, d in out[:3]:
        assert all(b == 0xff for b in img[o:o + len(d)]), f'{o + BASE:x} not free'
    return out
