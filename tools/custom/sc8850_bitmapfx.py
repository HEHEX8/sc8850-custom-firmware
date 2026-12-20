#!/usr/bin/env python3
"""MIDI 越しのビットマップ表示を速くする (改造ファーム): 表示の SysEx (Roland のモデル ID 0x45、DT1) に、純正の番地と
並べて番地を足す。絵の一部を変えてすぐに出せるようにする (DIN 越しの動画)。

純正 (変えない): 10 00 00 文字、10 01 00 16 x 16 ドット、20 0n 00 (n = 0..15) 全画面のビットマップのページ。ページ 15 の後に
出す (tools/custom/sc8850_bitmap_sysex.py)。表示のバッファーは 1728 バイト = 64 行 x 27 バイト、1 バイトに 6 ドット (ビット 5
= 左、1 = 暗)。本体は最後の更新から約 4.5 s 出し、その後に演奏の画面に戻る (キーを押すと
すぐ閉じる)。

足すもの:
  20 1n 00  (n = 0..15)  ページ n (108 バイト) を 20 0n 00 と同じく写し、すぐ出す (15 だけでなくどのページでも)
  21 rr 00  rr からの行をビット列から更新し、出す
  22 rr 00  同じだが出さない (何通も要るコマの、最初のほうの通のため)
  30 xx xx  USB のフラッシュの更新へ渡す (tools/custom/sc8850_usbflash.py、FLASH_ENTRY)
ビット列 (Build 0023。Build 0018-0022 のバイト演算の列に替わる): データ・バイトの 7 ビットを上位から。行ごとに
0 = 変わらない、または 1 + モード (2 ビット) + その行の変わり目 (色が変わるドット 0..159。行は明で始まる):
  00 絶対: gamma(数 + 1)、その後に各々を gamma(前の変わり目からの間、-1 から始める)
  01 古い行の変わり目 (同じ数)、各々を sgn だけ動かす
  10 新しい上の行の変わり目 (同じ数)、各々を sgn だけ動かす
  11 数の違う古い行: sgn(数 - 古い数)、古いものを sgn だけ動かし、残りは間として
gamma(n)、n >= 1: Elias のガンマ符号。sgn(d): gamma(|d| + 1)、d = 0 でなければ続けて符号のビット (1 = 負)。行の新しい
変わり目は、解くそばから古いものと組にし、各組の間のドットを反転する。行の変わり目は
DRAM に持つ (CACHE: 0xA5、数、1 行に最大 30 個の位置。起動時に 0 = 不明、その後はバッファーから走査する)。
10 xx / 20 xx でそれを忘れる。30 fps の Bad Apple: 0018 の列の約半分のバイト (いちばん重い場面 7 s で 68 kB -> 30 kB)。
そこでの復号は 1 コマ約 4.7 ms (エミュ)。

写像の手順 0x20d09c (番地 -> 係の番号。モデル 0x45 の DT1 の経路 0x20cf36 から R4 = メッセージで 1 回呼ばれる) を
つなぎ (stub) への跳びに替える。つなぎは純正の番地を元どおり写し、新しい番地は自分で扱う
(18 = 「純正の係なし」を返す)。出す = 0x21f084 でページ 15 がすること: 表示の作業域 (*0x1000600)() の重ね合わせの旗
+0x720 のビット 2、その後 0x2942 で MAIN へイベント 0x200。

    local/venv/bin/python tools/custom/sc8850_bitmapfx.py --frames a.png b.png ... --out anim.mid [--fps 8]
つなぎは tools/custom/sh2asm.py の命令の名前で書く (STUB_SRC)。
"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
STUB = 0x2d2000
FLASH_ENTRY = 0x2dc000          # tools/custom/sc8850_usbflash.py の ENTRY
MAP_FN = 0x20d09c
PAGE_COPY = 0x21f084            # (R4 = 108 データ・バイト、R5 = ページ): 作業域へ写す (ページ 15 なら出す)
GET_WORK = 0x1000600            # RAM の語: 表示の作業域を返す関数へのポインター
POST_EVENT = 0x2942             # 内蔵 ROM: (R4 = イベントの語、R5 = ビット)
DIV6, MOD6 = 0x2b5600, 0x2b5500  # x = 0..255 の x // 6 と x % 6 (tools/custom/sc8850_drawfast.py)
TABLES = 0x2d3c00               # 下の tables()
HEAD, TAIL, FIRST = TABLES, TABLES + 8, TABLES + 16
HEADX, TAILX = TABLES + 0x60, TABLES + 0x110   # ドット 0..160 ごとに: HEAD[x % 6]、TAIL[x % 6]
CACHE = 0x1078000               # DRAM (0x1063a6c より上は空き、起動時に 0): 64 行 x 32 B の変わり目
SCR_NEW, SCR_OLD, SCR_ABOVE = 0x1078800, 0x1078900, 0x1078a00   # 一覧: 数、その後に最大 160 個の位置
EVENT_WORD, EVENT_BITS, FLAG_OFF = 0xfffff220, 0x200, 0x720
BUF_OFF, BUF_LEN = 96, 1728
ROWS, ROW, W, H = 64, 27, 160, 64
# Build 0157 (第 118 回): 21 / 22 の復号を受信の側 (SCRX、優先度が高い) から MAIN の 25 ms ごとの処理へ移す。
# SCRX は通を DRAM の輪へ写すだけ。MAIN の周期の処理 (定数 0x2748dc、sc8850_meterfps.py と同じ入口) の前で輪から取り出して
# 裏のバッファ BACK に復号し、21 のとき触った行だけを割り込みを止めて表のバッファへ写し、最後に描き直しを頼む。
# MAIN は SERV と同じ優先度なので、発音を遅らせるのは受信と輪への写しだけ。描くのも MAIN なので 2 コマの混ざりも起きない。
# (アイドル・タスクで復号する案はエミュで試し、SERV が空きをほぼ使い切って絵が中央 2.6 秒遅れ、輪もあふれたのでやめた)
# DRAM 0x107c000-0x107e000 (USB 書き換えの RAMCODE 0x1079000- の上の方。RAMCODE は書き換えの最後に割り込みを止めて使い、そのまま再起動する)
QSTUB = 0x2d1800                 # フラッシュ (pronfast の CLONE 0x2d1000-0x2d13b4 の後ろ、stub 0x2d2000 の手前)
QSTUB_END = 0x2d2000
QVARS = 0x107c000
VWR, VRD, VDROP, VLO, VHI, VSYNC = (QVARS + 4 * k for k in range(6))   # 書く位置 / 読む位置 / 捨てた通の数 / 写す行の始まり / 終わり / 裏が表と同じ
# QVARS + 0x40 / 0x44 は sc8850_lcdoff.py の旗 (FLAG / BLANKED)
RAWTMP = QVARS + 0x60            # (2026-12-19) 生の行の最後の半端を解く控え (8 B)
# (2026-12-19) USB の近道 (fastd): 表示の SysEx を SCRX を通さずに組み立てて輪へ
DBUSY = QVARS + 0x68             # 輪を空にする処理 (drain) の最中 (MAIN が入っていたら USB0 は入らない)
FSTATE = QVARS + 0x70            # 近道の状態 (0 待ち / 1 F0 41 dev を控えた / 2 組み立て中)、+4 控えたパケット、+8 書く位置
MSGBUF, MSGMAX = 0x107a800, 0x300   # 組み立て場所 (Build 0179: VIMG 0x107a000-0x107a6c0 の後ろ。USB 書き換えの RAMCODE の範囲だが COMMIT の後は再起動する)
# Build 0177〜0178 は 0x1078c00 に置き、sendlend の貸し借りの表 0x1078e00-0x1078e64 を長い表示の通で上書きしていた
# (表が壊れると再起動まで、コーラス・ディレイのセルの付け替えがでたらめに走り、鳴っている音が途切れた。2026-12-19)
Q5PUT = 0x25a846                 # 純正: パケット (r4 の値) を列 5 へ (r5 = 5)。満杯なら 1
VIMG, XMODE, XS_FLUSH, XTICK, DMA_ST = 0x107a000, 0x1063e20, 0x2b4200, 0xfffff004, 0xffff86dc   # (2026-12-19) sc8850_xferscreen の VIMG / usbflash の XMODE / XS_FLUSH / ミリ秒の数
NOTE_FAST = None                 # ノートの近道 (sc8850_notefast.fast_addr()、mods が入れる)。表示でないパケットはここへ
ISTACK = 0x107c500               # 復号する間の自前のスタック (0x107c100- の 1 KiB、割り込みもここに積む)
BACK = 0x107c600                 # 裏のバッファ 1728 B
RING, RSIZE = 0x107cd00, 0x1300  # 通の輪 (F0 から F7 まで、そのまま。0 = ここで先頭へ折り返す印)
TICK_LITERAL = 0x2748dc          # MAIN の周期の処理がこの定数を通して呼ぶ (純正 0x295238。sc8850_meterfps.py / meterout.py がつないでいる)
ROM_TICK = 0x295238


class Asm:
    """小さな SH-2 のアセンブラー: 語、8 ビット (bt/bf) と 12 ビット (bra/bsr) の分岐のラベル、32 ビットのリテラル・プール。"""

    def __init__(self, org):
        self.org, self.w, self.lits, self.fix, self.labels = org, [], [], [], {}

    def lit(self, reg, v):
        self.lits.append((len(self.w), v))
        self.w.append(0xd000 | (reg << 8))

    def br(self, op, label):            # bt 0x89, bf 0x8b, bt/s 0x8d, bf/s 0x8f
        self.fix.append((len(self.w), op, label, 8))
        self.w.append(0)

    def bra(self, label):
        self.fix.append((len(self.w), 0xa, label, 12))
        self.w.append(0)

    def bsr(self, label):
        self.fix.append((len(self.w), 0xb, label, 12))
        self.w.append(0)

    def label(self, name):
        assert name not in self.labels, name
        self.labels[name] = len(self.w)

    def finish(self):
        for at, op, lab, bits in self.fix:
            d = self.labels[lab] - (at + 2)
            if bits == 8:
                assert -128 <= d < 128, lab
                self.w[at] = (op << 8) | (d & 0xff)
            else:
                assert -2048 <= d < 2048, lab
                self.w[at] = (op << 12) | (d & 0xfff)
        while (self.org + 2 * len(self.w)) % 4:
            self.w.append(0x0009)
        pool = len(self.w)
        for k, (at, v) in enumerate(self.lits):
            slot = pool + 2 * k
            disp = (self.org + 2 * slot - ((self.org + 2 * at) & ~3) - 4) // 4
            assert 0 <= disp < 256, disp
            self.w[at] |= disp
            self.w += [v >> 16, v & 0xffff]
        return b''.join(x.to_bytes(2, 'big') for x in self.w)


STUB_SRC = """
        mov.b   @(5,r4),r0
        mov     r0,r1
        mov.b   @(6,r4),r0
        mov     r0,r2
        mov.b   @(7,r4),r0
        mov     r0,r3
        mov     r1,r0               ; 10 xx / 20 xx はバッファーに描くことがある: 行の変わり目を忘れる
        cmp/eq  #0x10,r0
        bt      inv_go
        cmp/eq  #0x20,r0
        bf      go
inv_go: mov.l   #VSYNC,r6           ; (Build 0157) 表のバッファが書かれる: 復号の前に裏のバッファへ写し直させる
        mov     #0,r7
        mov.l   r7,@r6
go:     mov     r1,r0
        cmp/eq  #0x10,r0
        bf      not10
        mov     r3,r0               ; 10 00 00 文字 / 10 01 00 ドット: 純正の係 0 / 1
        tst     r0,r0
        bf      ret18
        mov     r2,r0
        cmp/eq  #0,r0
        bt      ret0
        cmp/eq  #1,r0
        bt      ret1
        bra     ret18
        nop
not10:  cmp/eq  #0x20,r0
        bf      not20
        mov     r3,r0
        tst     r0,r0
        bf      ret18
        mov     r2,r0
        mov     #16,r5
        cmp/hs  r5,r0
        bt      page
        rts                         ; 純正のページ 20 0n 00: 係 2 + n
        add     #2,r0
page:   mov     #32,r5              ; 20 1n 00: ページ n を写し、出す
        cmp/hs  r5,r0
        bt      ret18
        add     #-16,r0
        mov     r0,r5
        sts.l   pr,@-r15
        add     #8,r4
        mov.l   #PAGE_COPY,r1
        jsr     @r1
        nop
        bsr     show
        nop
        lds.l   @r15+,pr
ret18:  rts
        mov     #18,r0
ret0:   rts
        mov     #0,r0
ret1:   rts
        mov     #1,r0
flash:  mov.l   #FLASH_ENTRY,r1     ; 30 xx xx: USB のフラッシュの更新 (tools/custom/sc8850_usbflash.py)、r4 = メッセージ
        jmp     @r1
        nop

; ---- 21 rr 00 (出す) / 22 rr 00: rr からの行をビット列で (符号器: frame_messages、手本: apply)
; モード 00 の行は消してまるごと描く (同期し直す点)。ほかの行の新しい変わり目 N は列から来る
; (古い行の O か、上の行のものに対して)。各 N[k] は
; 解くそばから O[k] と組にし、2 つの間のドットを表示のバッファーで反転する (ドットの色は
; その前の変わり目の数の偶奇なので、O と N をどう組にしても、組にならないものを行の終わりまで反転すれば、
; O のドットが N のドットになる)。行の変わり目は CACHE に持つ (DRAM、1 行 32 B: 有効なら 0xA5、数、最大
; 30 個の位置)。有効な項のない行はバッファーから走査する。
; レジスター: r8 出す旗、r9 ビットのバッファー (次のビットはビット 31)、r10 データのポインター、r11 データの終わり、r12 r9 に残るビット数、
; r13 行、r14 局所の域 (= コマの後の r15。復号を打ち切ったときは r15 をここから戻す)
; 行の中: r2 まだ解く変わり目の数、r3 最後のもの、r4 / r5 O の次 / 終わり、r6 手本の次、
; r7 N の次を置く所 (gamma / sgn は r0、r1 を使う。put は r0、r1。flip は r2-r7 を保つ)
; 局所の域: 8 O の残りの数 (モード 11)、24 モード、28 行のポインター、32 表示のバッファー、4 O の一覧
not20:  cmp/eq  #0x21,r0
        bt      enq
        cmp/eq  #0x30,r0
        bt      flash
        cmp/eq  #0x23,r0            ; (2026-12-19) 23 / 24: 生の行 (QSTUB_SRC の raw)
        bt      enq
        cmp/eq  #0x24,r0
        bt      enq
        cmp/eq  #0x22,r0
        bf      ret18
enq:    mov.l   #ENQ,r1             ; (Build 0157) 受信の側は輪に写すだけ、復号は MAIN の周期の処理 (QSTUB_SRC)
        jmp     @r1
        nop
; delta: MAIN の周期の処理から呼ぶ。r4 = 通 (F0 から)、r2 = rr、r5 = 表示の旗 (いつも 0)。裏のバッファ BACK に復号する
delta:  sts.l   pr,@-r15
        mov.l   r8,@-r15
        mov.l   r9,@-r15
        mov.l   r10,@-r15
        mov.l   r11,@-r15
        mov.l   r12,@-r15
        mov.l   r13,@-r15
        mov.l   r14,@-r15
        add     #-40,r15
        mov     r15,r14
        mov     r5,r8
        mov     r2,r13
        mov     r4,r10
        add     #8,r10
        mov     r10,r11
scan:   mov.b   @r11+,r0
        cmp/pz  r0
        bt      scan
        add     #-2,r11             ; 終わり = チェックサムのバイト
        mov     #0,r12
        mov.l   #BACK,r0
        mov.l   r0,@(32,r14)
        mov.l   #VLO,r1             ; 表へ写す行の始まり (触った最初の行) を控える
        mov.l   @r1,r0
        cmp/hs  r0,r13
        bt      rowloop
        mov.l   r13,@r1
rowloop: mov    #64,r0
        cmp/hs  r0,r13
        bt      done_n
        tst     r12,r12             ; 次のビット: 0 = 変わらない行
        bf      rl_1
        cmp/hs  r11,r10
        bt      done_n
        mov.b   @r10+,r9
        shll16  r9
        shll8   r9
        shll    r9
        mov     #7,r12
rl_1:   shll    r9
        bt/s    changed
        add     #-1,r12
        bra     rowloop
        add     #1,r13
done_n: bra     done
        nop
changed: bsr    getbit
        nop
        movt    r6
        shll    r6
        bsr     getbit
        nop
        movt    r0
        or      r0,r6
        mov.l   r6,@(24,r14)
        mov     r13,r1              ; 行のポインター = バッファー + 27 y
        shll2   r1
        mov     r1,r2
        shll    r1
        shll    r1
        shll    r1
        sub     r2,r1
        sub     r13,r1
        mov.l   @(32,r14),r0
        add     r0,r1
        mov.l   r1,@(28,r14)
        mov     r13,r4              ; O
        mov.l   #SCR_OLD,r5
        bsr     getlist
        nop
        mov.l   r0,@(4,r14)
        mov.l   @(24,r14),r0
        cmp/eq  #0,r0
        bt      m_abs
        cmp/eq  #3,r0
        bt      m_idx
        cmp/eq  #2,r0
        bf      m_prev
        tst     r13,r13             ; 上の行から (行 0 の上にはない)
        bt      abort_n
        mov     r13,r4
        add     #-1,r4
        mov.l   #SCR_ABOVE,r5
        bsr     getlist
        nop
        bra     m_go
        mov     r0,r6
abort_n: bra    abort
        nop
m_prev: mov.l   @(4,r14),r6         ; 古い行から
m_go:   mov.b   @r6+,r2             ; 手本にある数だけ、各々を動かす
        bsr     setup
        extu.b  r2,r2
m_rl:   tst     r2,r2
        bt      m_end
        SGN_INLINE
        mov.b   @r6+,r1
        extu.b  r1,r1
        add     r1,r0
        bsr     put
        nop
        bra     m_rl
        add     #-1,r2
m_abs:  bsr     setup               ; 絶対: 数 + 1、その後に間。行は消してまるごと描く
        nop                         ; (O は無視: バッファーや持っている変わり目が何であっても正しい)
        mov     r5,r4
        mov.l   @(28,r14),r1
        mov     #27,r2
        mov     #0,r0
ab_clr: mov.b   r0,@r1
        dt      r2
        bf/s    ab_clr
        add     #1,r1
        bsr     gamma
        nop
        add     #-1,r0
        mov     r0,r2
m_al:   tst     r2,r2
        bt      m_end
        bsr     gamma
        nop
        add     r3,r0
        bsr     put
        nop
        bra     m_al
        add     #-1,r2
m_idx:  bsr     setup               ; 数の違う古い行
        nop
        mov.l   @(4,r14),r6
        mov.b   @r6+,r1
        extu.b  r1,r1
        mov.l   r1,@(8,r14)
        bsr     sgn
        nop
        mov.l   @(8,r14),r1
        add     r1,r0
        mov     r0,r2
m_il:   cmp/pl  r2
        bf      m_end
        mov.l   @(8,r14),r1
        tst     r1,r1
        bt      m_inew
        add     #-1,r1
        mov.l   r1,@(8,r14)
        bsr     sgn
        nop
        mov.b   @r6+,r1
        extu.b  r1,r1
        add     r1,r0
        bsr     put
        nop
        bra     m_il
        add     #-1,r2
m_inew: bsr     gamma
        nop
        add     r3,r0
        bsr     put
        nop
        bra     m_il
        add     #-1,r2
m_end:  cmp/hs  r5,r4               ; O の組にならなかった変わり目: 終わりまで反転
        bt      m_fin
        mov.b   @r4+,r1
        extu.b  r1,r1
        mov     #-96,r0
        bsr     flip
        extu.b  r0,r0
        bra     m_end
        nop
m_fin:  mov.l   #SCR_NEW,r1         ; N の数、その後に N を持つ
        mov     r7,r0
        sub     r1,r0
        add     #-1,r0
        mov.b   r0,@r1
        mov     r13,r4
        bsr     cache_put
        nop
        bra     rowloop
        add     #1,r13
abort:  mov     r14,r15             ; 壊れた列: この行の変わり目はもう分からない
        mov     r13,r0
        mov     #64,r1
        cmp/hs  r1,r0
        bt      done
        shll2   r0
        shll2   r0
        shll    r0
        mov.l   #CACHE,r1
        add     r1,r0
        mov     #0,r1
        mov.b   r1,@r0
done:   mov.l   #VHI,r1             ; 表へ写す行の終わり (触った最後の行 + 1、64 まで) を控える
        mov     r13,r0
        add     #1,r0
        mov     #64,r2
        cmp/hs  r2,r0
        bf      hi_1
        mov     r2,r0
hi_1:   mov.l   @r1,r2
        cmp/hs  r0,r2
        bt      hi_2
        mov.l   r0,@r1
hi_2:   tst     r8,r8
        bt      out
        bsr     show
        nop
out:    add     #40,r15
        mov.l   @r15+,r14
        mov.l   @r15+,r13
        mov.l   @r15+,r12
        mov.l   @r15+,r11
        mov.l   @r15+,r10
        mov.l   @r15+,r9
        mov.l   @r15+,r8
        lds.l   @r15+,pr
        rts
        mov     #18,r0
        .pool

setup:  mov.l   @(4,r14),r4         ; O の位置と終わり、N は空、最後 = -1
        mov.b   @r4+,r5
        extu.b  r5,r5
        add     r4,r5
        mov.l   #SCR_NEW,r7
        add     #1,r7
        rts
        mov     #-1,r3

put:    mov     r3,r1               ; 次の変わり目 r0: 最後のものより上に置く (160 以上: なし、持たない)、
        add     #1,r1               ; O の次と組にし、間のドットを反転
        cmp/ge  r1,r0
        bt      pu_lo
        mov     r1,r0
pu_lo:  mov     #-96,r1
        extu.b  r1,r1
        cmp/ge  r1,r0
        bf      pu_st
        bra     pu_pair
        mov     r1,r0
pu_st:  mov.b   r0,@r7
        add     #1,r7
pu_pair: mov    r0,r3
        cmp/hs  r5,r4
        bt      pu_alone
        mov.b   @r4+,r1
        extu.b  r1,r1
        cmp/eq  r0,r1
        bt      pu_ret
        cmp/gt  r0,r1
        bf      flip                ; O が N より前: [r1, r0) を反転
        xor     r0,r1
        xor     r1,r0
        xor     r0,r1
        bra     flip
        nop
pu_alone: mov   r0,r1               ; O が残っていない: ここから終わりまで反転
        mov     #-96,r0
        bra     flip
        extu.b  r0,r0
pu_ret: rts
        nop

flip:   cmp/ge  r0,r1               ; 行のドット r1 .. r0 - 1 を xor (r2-r7 を保つ)
        bt      fl_ret0
        mov.l   r2,@-r15
        mov.l   r3,@-r15
        mov.l   r4,@-r15
        mov.l   #DIV6,r2
        mov.b   @(r0,r2),r3         ; 最後のバイト
        mov.l   #TAILX,r4
        mov.b   @(r0,r4),r4         ; その、終わりより前のドット
        mov     r1,r0
        mov.b   @(r0,r2),r2         ; 最初のバイト
        mov.l   #HEADX,r1
        mov.b   @(r0,r1),r1         ; その、最初のものからのドット
        mov.l   @(28,r14),r0
        add     r0,r2
        add     r0,r3
        cmp/eq  r2,r3
        bf      fl_m
        and     r4,r1
        mov.b   @r2,r0
        xor     r1,r0
        bra     fl_out
        mov.b   r0,@r2
fl_m:   mov.b   @r2,r0
        xor     r1,r0
        mov.b   r0,@r2
        add     #1,r2
        mov     #0x3f,r1
fl_f:   cmp/hs  r3,r2
        bt      fl_t
        mov.b   @r2,r0
        xor     r1,r0
        mov.b   r0,@r2
        bra     fl_f
        add     #1,r2
fl_t:   mov.b   @r3,r0
        xor     r4,r0
        mov.b   r0,@r3
fl_out: mov.l   @r15+,r4
        mov.l   @r15+,r3
        mov.l   @r15+,r2
fl_ret0: rts
        nop
        .pool

getbit: tst     r12,r12             ; -> T = 次のビット
        bf      gb_have
        cmp/hs  r11,r10
        bt      ab2
        mov.b   @r10+,r9
        shll16  r9
        shll8   r9
        shll    r9
        mov     #7,r12
gb_have: shll   r9
        rts
        add     #-1,r12

gamma:  mov     #0,r1               ; -> r0 (Elias のガンマ符号、先頭の 0 は最大 8 個。ビットはその場で読む)
g_z:    tst     r12,r12
        bf      g_z1
        cmp/hs  r11,r10
        bt      ab2
        mov.b   @r10+,r9
        shll16  r9
        shll8   r9
        shll    r9
        mov     #7,r12
g_z1:   shll    r9
        bt/s    g_one
        add     #-1,r12
        add     #1,r1
        mov     #9,r0
        cmp/hs  r0,r1
        bt      ab2
        bra     g_z
        nop
g_one:  tst     r1,r1
        bt/s    g_done
        mov     #1,r0
g_l:    tst     r12,r12
        bf      g_l1
        cmp/hs  r11,r10
        bt      ab2
        mov.b   @r10+,r9
        shll16  r9
        shll8   r9
        shll    r9
        mov     #7,r12
g_l1:   shll    r9
        rotcl   r0
        dt      r1
        bf/s    g_l
        add     #-1,r12
g_done: rts
        nop
ab2:    bra     abort
        nop

sgn:    sts.l   pr,@-r15            ; -> r0 = gamma - 1、続く符号のビットが 1 なら負
        bsr     gamma
        nop
        lds.l   @r15+,pr
        add     #-1,r0
        tst     r0,r0
        bt      s_ret
        tst     r12,r12
        bf      s_1
        cmp/hs  r11,r10
        bt      ab2
        mov.b   @r10+,r9
        shll16  r9
        shll8   r9
        shll    r9
        mov     #7,r12
s_1:    shll    r9
        bf/s    s_ret
        add     #-1,r12
        neg     r0,r0
s_ret:  rts
        nop

getlist: mov    r4,r0               ; -> r0 = 行 r4 の変わり目: そのキャッシュの項、または r5 へ走査した行
        shll2   r0
        shll2   r0
        shll    r0
        mov.l   #CACHE,r1
        add     r1,r0
        mov.b   @r0,r1
        mov     #-91,r2             ; 0xA5
        cmp/eq  r1,r2
        bf      gl_scan
        rts
        add     #1,r0
gl_scan: mov.l  r8,@-r15
        mov     r4,r1
        shll2   r1
        mov     r1,r2
        shll    r1
        shll    r1
        shll    r1
        sub     r2,r1
        sub     r4,r1
        mov.l   @(32,r14),r6
        add     r1,r6               ; バッファーの中の行
        mov     #0,r1               ; 数
        mov     #0,r2               ; バイト
        mov     #0,r3               ; ここまでの色 (バイトで)
        mov     #0x3f,r7            ; そのバイトでまだ見るドット
sc_b:   mov     r2,r0
        cmp/eq  #26,r0
        bf      sc_x
        mov     #0x3c,r0            ; 最後のバイト: ドット 156-159 だけ
        and     r0,r7
sc_x:   mov     r2,r0
        mov.b   @(r0,r6),r0
        xor     r3,r0
        and     r7,r0
        tst     r0,r0
        bf      sc_f
        add     #1,r2
        mov     #27,r0
        cmp/ge  r0,r2
        bt      sc_end
        bra     sc_b
        mov     #0x3f,r7
sc_f:   mov.l   #FIRST,r4
        mov.b   @(r0,r4),r4         ; バイトの中のドット
        mov     r2,r0
        shll    r0
        add     r2,r0
        shll    r0
        add     r4,r0
        add     #1,r1
        mov     r5,r8
        add     r1,r8
        mov.b   r0,@r8
        mov     #0x3f,r0
        xor     r0,r3
        mov.l   #HEAD,r8
        add     #1,r4
        mov     r4,r0
        mov.b   @(r0,r8),r0
        bra     sc_x
        and     r0,r7
sc_end: mov.b   r1,@r5
        mov     r5,r0
        rts
        mov.l   @r15+,r8
        .pool

cache_put: mov  r4,r0               ; N を行 r4 の変わり目として持つ (30 を超えたら項は無効)
        shll2   r0
        shll2   r0
        shll    r0
        mov.l   #CACHE,r1
        add     r0,r1
        mov.l   #SCR_NEW,r2
        mov.b   @r2,r3
        extu.b  r3,r3
        mov     #31,r0
        cmp/hs  r0,r3
        bt      cp_inv
        mov     #-91,r0
        mov.b   r0,@r1
        add     #1,r1
        add     #1,r3
cp_l:   mov.b   @r2+,r0
        mov.b   r0,@r1
        dt      r3
        bf/s    cp_l
        add     #1,r1
        rts
        nop
cp_inv: mov     #0,r0
        rts
        mov.b   r0,@r1

inval:  mov.l   r0,@-r15            ; 全ての行の変わり目を忘れる (r0-r5 を保つ)
        mov.l   #CACHE,r6
        mov     #64,r7
        mov     #0,r0
iv_l:   mov.b   r0,@r6
        dt      r7
        bf/s    iv_l
        add     #32,r6
        rts
        mov.l   @r15+,r0

show:   sts.l   pr,@-r15            ; (pr = 呼び手) 旗 + イベント。0x21f084 がページ 15 でするのと同じ
        mov.l   #GET_WORK,r1
        mov.l   @r1,r1
        jsr     @r1
        nop
        lds.l   @r15+,pr
        mov     r0,r7
        mov.l   #FLAG_OFF,r0
        mov.w   @(r0,r7),r2
        mov     #4,r3
        or      r3,r2
        mov.w   r2,@(r0,r7)
        mov.l   #EVENT_WORD,r4
        mov.l   #EVENT_BITS,r5
        mov.l   #POST_EVENT,r1
        jmp     @r1
        nop
"""


# よく通るループ用の sgn をその場に (r0 = 値。r1 を使う。ab2 で打ち切る)
SGN_INLINE = """
        mov     #0,r1
i_z:    tst     r12,r12
        bf      i_z1
        cmp/hs  r11,r10
        bt      ab3
        mov.b   @r10+,r9
        shll16  r9
        shll8   r9
        shll    r9
        mov     #7,r12
i_z1:   shll    r9
        bt/s    i_one
        add     #-1,r12
        bra     i_z
        add     #1,r1
ab3:    bra     abort
        nop
i_one:  tst     r1,r1
        bt/s    i_done              ; '1': 0
        mov     #0,r0
        mov     #9,r0
        cmp/hs  r0,r1
        bt      ab3
        mov     #1,r0
i_l:    tst     r12,r12
        bf      i_l1
        cmp/hs  r11,r10
        bt      ab3
        mov.b   @r10+,r9
        shll16  r9
        shll8   r9
        shll    r9
        mov     #7,r12
i_l1:   shll    r9
        rotcl   r0
        dt      r1
        bf/s    i_l
        add     #-1,r12
        add     #-1,r0              ; |d| (>= 1): 符号のビット
        tst     r12,r12
        bf      i_s1
        cmp/hs  r11,r10
        bt      ab3
        mov.b   @r10+,r9
        shll16  r9
        shll8   r9
        shll    r9
        mov     #7,r12
i_s1:   shll    r9
        bf/s    i_done
        add     #-1,r12
        bra     i_done
        neg     r0,r0
i_done:
"""


# Build 0157: 受信の側の輪への書き込み (ENQ) と、MAIN の周期の処理での復号・表への写し
QSTUB_SRC = """
; ---- enq: SCRX から (stub の 21 / 22 から跳んでくる)。r4 = 通の先頭 (F0)。r0〜r7 は使ってよい。18 を返す
enq:    mov     r4,r1
        add     #1,r1
eq_l:   mov.b   @r1+,r0
        cmp/pz  r0
        bt      eq_l
        sub     r4,r1               ; r1 = 長さ (F0 から F7 まで)
        mov.l   #VWR,r6
        mov.l   @r6,r2              ; wr
        mov.l   @(4,r6),r3          ; rd
        mov.l   #RSIZE,r7
        mov     r2,r5
        add     r1,r5               ; wr + n
        cmp/hs  r3,r2
        bf      eq_lt               ; wr < rd
        cmp/hs  r7,r5
        bf      eq_put              ; 終わりまでに入る (wr + n < RSIZE)
        cmp/hs  r3,r1               ; 頭から入れる: n < rd が要る
        bt      eq_drop
        mov.l   #RING,r0            ; ここに折り返しの印
        add     r2,r0
        mov     #0,r5
        mov.b   r5,@r0
        mov     #0,r2
        bra     eq_put
        mov     r1,r5
eq_lt:  cmp/hs  r3,r5               ; wr + n < rd が要る (追いつかない)
        bt      eq_drop
eq_put: mov.l   #RING,r0
        add     r2,r0
        mov     r1,r7
eq_c:   mov.b   @r4+,r3
        mov.b   r3,@r0
        dt      r7
        bf/s    eq_c
        add     #1,r0
        mov.l   r5,@r6              ; 写し終えてから wr を進める
        rts
        mov     #18,r0
eq_drop: mov.l  @(8,r6),r0          ; 入らない: 数えて捨てる
        add     #1,r0
        mov.l   r0,@(8,r6)
        rts
        mov     #18,r0
        .pool

; ---- tick: MAIN の周期の処理の前 (C の呼び出し: r0〜r3 は壊してよい、r4〜r7 は元の呼び先のために戻す)。輪が空なら元の呼び先へ
tick:   mov.l   #VWR,r1
        mov.l   @r1,r0
        mov.l   @(4,r1),r2
        cmp/eq  r0,r2
        bf      id_go
id_next: mov.l  #TICK_NEXT,r0
        jmp     @r0
        nop
id_go:  sts.l   pr,@-r15            ; (2026-12-19) 輪を空にする処理は drain に分けた (USB の近道からも呼ぶ)
        mov.l   #DBUSY,r1
        mov.l   @r1,r0
        tst     r0,r0
        bf      id_skip             ; 万一の入れ子は避ける
        bsr     drain
        nop
id_skip: lds.l  @r15+,pr
        bra     id_next
        nop

; ---- drain: 輪の通を全部復号して、21 / 23 があれば表へ写して描き直しを頼む。r0〜r2 を壊す (r3〜r14 は戻す)。自前のスタックで動く
drain:  mov.l   #DBUSY,r1           ; 先に印 (自前のスタックへ移る前に)
        mov     #1,r0
        mov.l   r0,@r1
        mov     r15,r0              ; 自前のスタックへ
        mov.l   #ISTACK,r15
        mov.l   r0,@-r15
        sts.l   pr,@-r15
        mov.l   r3,@-r15
        mov.l   r4,@-r15
        mov.l   r5,@-r15
        mov.l   r6,@-r15
        mov.l   r7,@-r15
        mov.l   r8,@-r15
        mov.l   r9,@-r15
        mov.l   r10,@-r15
        mov.l   r11,@-r15
        mov.l   r12,@-r15
        mov.l   r13,@-r15
        mov.l   r14,@-r15
        mov     #0,r11              ; 21 を表へ写したか (r11 は delta が戻す)
id_l:   mov.l   #VWR,r1
        mov.l   @r1,r0
        mov.l   @(4,r1),r2
        cmp/eq  r0,r2
        bt      id_end
        mov.l   #RING,r4
        add     r2,r4
        mov.b   @r4,r0
        tst     r0,r0
        bf      id_msg
        mov     #0,r0               ; 折り返しの印: 先頭へ
        bra     id_l
        mov.l   r0,@(4,r1)
id_msg: mov.l   #VSYNC,r1
        mov.l   @r1,r0
        tst     r0,r0
        bf      id_dec
        mov     #1,r0               ; 先に旗を立てる (写す間に 10 / 20 が来たら次の通でまた写す)
        mov.l   r0,@r1
        mov.l   r4,@-r15
        bsr     sync
        nop
        mov.l   @r15+,r4
id_dec: mov     r4,r1               ; 通の長さ
        add     #1,r1
id_n:   mov.b   @r1+,r0
        cmp/pz  r0
        bt      id_n
        sub     r4,r1
        mov     r1,r9
        mov.b   @(5,r4),r0
        mov     r0,r10              ; 0x21 / 0x22
        mov.b   @(6,r4),r0
        mov     r0,r2               ; rr
        mov.b   @(7,r4),r0          ; (2026-12-19) 番地の 3 バイト目の bit 0: 解く前に裏のバッファを全面反転
        tst     #1,r0
        bt      id_ni
        mov.l   r2,@-r15
        mov.l   r4,@-r15
        mov.l   #INV_L,r0
        jsr     @r0
        nop
        mov.l   @r15+,r4
        mov.l   @r15+,r2
id_ni:  mov     r10,r0
        cmp/eq  #0x23,r0
        bt      id_raw
        cmp/eq  #0x24,r0
        bt      id_raw
        mov.l   #DELTA,r1
        jsr     @r1
        mov     #0,r5
        bra     id_adv
        nop
id_raw: mov.l   #RAW_L,r0           ; (2026-12-19) 生の行 (FASTD_SRC の raw)
        jsr     @r0
        nop
id_adv: mov.l   #VWR,r1             ; 復号が済んでから rd を進める (それまで受信の側はここを上書きしない)
        mov.l   @(4,r1),r0
        add     r9,r0
        mov.l   r0,@(4,r1)
        mov     r10,r0
        cmp/eq  #0x21,r0
        bt      id_cm
        cmp/eq  #0x23,r0
        bf      id_l
id_cm:  bsr     commit
        nop
        bra     id_l
        mov     #1,r11
id_end: tst     r11,r11             ; 描き直しは最後に 1 回 (溜まったコマは最後の絵だけ出る)
        bt      id_pop
        mov.l   #VPUSH_L,r1         ; (2026-12-19) 液晶へ直に送る (MAIN を待たない)
        jsr     @r1
        nop
        mov.l   #SHOW,r1
        jsr     @r1
        nop
id_pop: mov.l   @r15+,r14
        mov.l   @r15+,r13
        mov.l   @r15+,r12
        mov.l   @r15+,r11
        mov.l   @r15+,r10
        mov.l   @r15+,r9
        mov.l   @r15+,r8
        mov.l   @r15+,r7
        mov.l   @r15+,r6
        mov.l   @r15+,r5
        mov.l   @r15+,r4
        mov.l   @r15+,r3
        lds.l   @r15+,pr
        mov.l   @r15+,r15
        mov.l   #DBUSY,r1
        mov     #0,r0
        rts
        mov.l   r0,@r1
        .pool

; ---- commit: 裏の行 LO..HI-1 を表へ。割り込みを止めて写す (描き直しに半端な絵を見せない)。r7 は SR の控え
commit: sts.l   pr,@-r15
        mov.l   #GET_WORK,r1
        mov.l   @r1,r1
        jsr     @r1
        nop
        lds.l   @r15+,pr
        add     #96,r0
        mov     r0,r2               ; 表のバッファ
        mov.l   #VLO,r6
        mov.l   @r6,r0              ; LO
        mov.l   @(4,r6),r3          ; HI
        mov     #64,r1              ; 控えを空に
        mov.l   r1,@r6
        mov     #0,r1
        mov.l   r1,@(4,r6)
        cmp/hs  r3,r0
        bt      cm_ret              ; LO >= HI: 写すものなし
        sub     r0,r3               ; 行数
        mov     r0,r1               ; 27 LO
        shll2   r1
        mov     r1,r5
        shll    r1
        shll    r1
        shll    r1
        sub     r5,r1
        sub     r0,r1
        add     r1,r2               ; 写す先
        mov.l   #BACK,r0
        add     r0,r1               ; 写す元
        mov     r3,r0               ; 27 行数 = バイト数
        shll2   r0
        mov     r0,r5
        shll    r0
        shll    r0
        shll    r0
        sub     r5,r0
        sub     r3,r0
        mov     r0,r3
        stc     sr,r7
        mov     r7,r0
        or      #0xf0,r0
        ldc     r0,sr
        sts.l   pr,@-r15
        bsr     copy
        nop
        lds.l   @r15+,pr
        ldc     r7,sr
cm_ret: rts
        nop

; ---- sync: 表 → 裏をまるごと写し、行の境目の控えを捨てる (10 xx / 20 xx の後と起動後の最初)
sync:   sts.l   pr,@-r15
        mov.l   #GET_WORK,r1
        mov.l   @r1,r1
        jsr     @r1
        nop
        add     #96,r0
        mov     r0,r1
        mov.l   #BACK,r2
        mov.l   #BUF_LEN,r3
        bsr     copy
        nop
        mov.l   #INVAL,r1
        jsr     @r1
        nop
        lds.l   @r15+,pr
        rts
        nop

; ---- copy: r1 元、r2 先、r3 バイト数 (r0, r4〜r6 を使う。r7 は触らない)
copy:   tst     r3,r3
        bt      cp_ret
        mov     r1,r0
        xor     r2,r0
        tst     #3,r0
        bf      cp_bl               ; 4 の倍数のそろい方が違う: バイトで
cp_h:   mov     r1,r0
        tst     #3,r0
        bt      cp_al
        mov.b   @r1+,r0
        mov.b   r0,@r2
        add     #1,r2
        dt      r3
        bf      cp_h
        rts
        nop
cp_al:  mov     #16,r0
cp_4:   cmp/hs  r0,r3
        bf      cp_b
        mov.l   @r1+,r4
        mov.l   @r1+,r5
        mov.l   @r1+,r6
        mov.l   r4,@r2
        mov.l   r5,@(4,r2)
        mov.l   r6,@(8,r2)
        mov.l   @r1+,r4
        mov.l   r4,@(12,r2)
        add     #16,r2
        bra     cp_4
        add     #-16,r3
cp_b:   tst     r3,r3
        bt      cp_ret
cp_bl:  mov.b   @r1+,r0
        mov.b   r0,@r2
        add     #1,r2
        dt      r3
        bf      cp_bl
cp_ret: rts
        nop
        .pool

"""

# (2026-12-19、Build 0177) USB の近道と生の行の復号。QSTUB は servtight の slot2 (0x2d1c00-) の手前までなので別の場所に置く
FASTD_ORG, FASTD_LIMIT = 0x2d2c00, 0x2d3000   # 空きフラッシュ (romdump の DUMP 0x2d2600-0x2d2a28 の後ろ、usblog の試し 0x2d3000- の前)
FASTD_SRC = """
; ---- fastd (2026-12-19): USB0 の受信ループ (sc8850_usbfast.py) から 4 バイトそろうたびに。r4 = パケット [ケーブル|CIN][b1][b2][b3]。
; 表示の SysEx F0 41 dev 45 12 aa (aa = 21〜24) は SCRX を通さず MSGBUF に組み立て、F7 で輪へ (enq)。生の行 (23 / 24) で終わったら、
; MAIN が復号中でなければここで輪を空にする (drain)。T = 1: 受け取った。表示でなければノートの近道 (NOTE_FAST) へ。r0〜r7 を使う
fastd:  mov.l   #FSTATE,r6
        mov.l   @r6,r0
        tst     r0,r0
        bf      fd_st
        mov.l   #0x0fffff00,r2      ; 待ち: [4][F0][41] (ケーブルと dev は見ない)
        mov     r4,r1
        and     r2,r1
        mov.l   #0x04f04100,r2
        cmp/eq  r2,r1
        bf      fd_note
        mov.l   r4,@(4,r6)          ; 控える
        mov     #1,r0
        mov.l   r0,@r6
        rts
        sett
fd_note: mov.l  #NOTE_FAST,r0
        jmp     @r0
        nop
fd_st:  cmp/eq  #1,r0
        bf      fd_in
        mov.l   #0x0fffff00,r2      ; F0 41 dev の次: [4][45][12][aa]
        mov     r4,r1
        and     r2,r1
        mov.l   #0x04451200,r2
        cmp/eq  r2,r1
        bf      fd_back
        extu.b  r4,r0
        add     #-0x21,r0
        mov     #4,r1
        cmp/hs  r1,r0
        bt      fd_back
        sts.l   pr,@-r15
        mov.l   #MSGBUF,r1
        mov.l   @(4,r6),r3
        bsr     put3
        nop
        bsr     put3
        mov     r4,r3
        lds.l   @r15+,pr
        mov.l   r1,@(8,r6)
        mov     #2,r0
        mov.l   r0,@r6
        rts
        sett
fd_back: mov    #0,r0               ; 表示でない: 控えを列 5 へ返し、今のパケットは元どおり (ループが列 5 へ入れて SCRX に合図)
        mov.l   r0,@r6
        sts.l   pr,@-r15
        mov.l   r4,@-r15
        mov.l   @(4,r6),r4
        mov.l   #Q5PUT,r0
        jsr     @r0
        mov     #5,r5
        mov.l   @r15+,r4
        lds.l   @r15+,pr
        rts
        clrt
fd_in:  mov     r4,r0               ; 組み立て中: CIN 4〜7 (SysEx) なら写す
        shlr16  r0
        shlr8   r0
        and     #15,r0
        mov     r0,r7
        add     #-4,r0
        mov     #4,r1
        cmp/hs  r1,r0
        bt      fd_note             ; SysEx でない (割り込んだリアルタイムなど): 元どおり、状態はそのまま
        mov.l   @(8,r6),r1
        mov.l   #MSGEND,r2
        cmp/hs  r2,r1
        bt      fd_abort
        sts.l   pr,@-r15
        bsr     put3
        mov     r4,r3
        mov.l   r1,@(8,r6)
        mov     r7,r0
        cmp/eq  #4,r0
        bt      fd_cont
        mov     #0,r0               ; 終わり (CIN 5〜7)
        mov.l   r0,@r6
        mov.l   #MSGBUF,r1          ; 生の行で、輪が空で、MAIN が復号中でなければ、輪を通さずにここで解く (fd_direct)
        mov.b   @(5,r1),r0
        cmp/eq  #0x23,r0
        bt      fd_raw
        cmp/eq  #0x24,r0
        bf      fd_enq
fd_raw: mov.l   #VWR_A,r1
        mov.l   @r1,r0
        mov.l   @(4,r1),r2
        cmp/eq  r0,r2
        bf      fd_enq
        mov.l   #DBUSY,r1
        mov.l   @r1,r0
        tst     r0,r0
        bt      fd_direct
fd_enq: mov.l   #MSGBUF,r4
        mov.l   #ENQ_L,r0
        jsr     @r0
        nop
        mov.l   #MSGBUF,r1
        mov.b   @(7,r1),r0          ; (Build 0178) 番地の 3 バイト目の bit 1: 送り手が「その場で解いてよい」と決めた (映像だけのとき)
        tst     #2,r0
        bf      fd_dr
        mov.b   @(5,r1),r0
        cmp/eq  #0x23,r0
        bt      fd_dr
        cmp/eq  #0x24,r0
        bf      fd_cont
fd_dr:  mov.l   #DBUSY,r1
        mov.l   @r1,r0
        tst     r0,r0
        bf      fd_cont
        mov.l   #DRAIN_L,r0
        jsr     @r0
        nop
fd_cont: lds.l  @r15+,pr
        rts
        sett
; fd_direct: MSGBUF の 23 / 24 をその場で解く (pr は積んである)。USB0 のループのレジスター r8〜r14 を守る
fd_direct: mov.l r8,@-r15
        mov.l   r9,@-r15
        mov.l   r10,@-r15
        mov.l   r11,@-r15
        mov.l   r12,@-r15
        mov.l   r13,@-r15
        mov.l   r14,@-r15
        mov.l   #DBUSY,r1
        mov     #1,r0
        mov.l   r0,@r1
        mov.l   #VSYNC_A,r1         ; 表と裏がそろっていなければ先に写す (drain と同じ)
        mov.l   @r1,r0
        tst     r0,r0
        bf      fx_1
        mov     #1,r0
        mov.l   r0,@r1
        mov.l   #SYNC_L,r0
        jsr     @r0
        nop
fx_1:   mov.l   #FSTATE,r1          ; 通の長さ: F7 は書いた最後の 3 バイトのどこか
        mov.l   @(8,r1),r9
        add     #-3,r9
        mov.b   @r9,r0
        cmp/pz  r0
        bf      fx_2
        add     #1,r9
        mov.b   @r9,r0
        cmp/pz  r0
        bf      fx_2
        add     #1,r9
fx_2:   add     #1,r9
        mov.l   #MSGBUF,r4
        sub     r4,r9               ; 長さ (F0〜F7)
        mov.b   @(6,r4),r0
        mov     r0,r2               ; rr
        mov.b   @(5,r4),r0
        mov     r0,r10
        mov.b   @(7,r4),r0          ; 反転の印
        tst     #1,r0
        bt      fx_ni
        mov     r2,r11              ; (r11 は退避してある)
        bsr     inv
        nop
        mov     r11,r2
        mov.l   #MSGBUF,r4
fx_ni:  mov.l   #RAW_L2,r0
        jsr     @r0
        nop
        mov     r10,r0
        cmp/eq  #0x23,r0
        bf      fx_3
        mov.l   #COMMIT_L,r0        ; 23: 表へ写し、液晶へ直に送り、描き直しも頼む
        jsr     @r0
        nop
        bsr     vpush
        nop
        mov.l   #SHOW_L,r0
        jsr     @r0
        nop
fx_3:   mov.l   #DBUSY,r1
        mov     #0,r0
        mov.l   r0,@r1
        mov.l   @r15+,r14
        mov.l   @r15+,r13
        mov.l   @r15+,r12
        mov.l   @r15+,r11
        mov.l   @r15+,r10
        mov.l   @r15+,r9
        mov.l   @r15+,r8
        lds.l   @r15+,pr
        rts
        sett
fd_abort: mov   #0,r0               ; 長すぎる: 捨てる
        mov.l   r0,@r6
        rts
        sett
put3:   mov     r3,r0               ; r3 の b1 b2 b3 を r1 へ、r1 を 3 進める
        shlr16  r0
        mov.b   r0,@r1
        mov     r3,r0
        shlr8   r0
        mov.b   r0,@(1,r1)
        mov     r3,r0
        mov.b   r0,@(2,r1)
        rts
        add     #3,r1
        .pool

; ---- vpush (2026-12-19): 裏のバッファ (最新のコマ) を DMA の形 (各バイト 2 ビット左、bit 7 が左) で VIMG へ写し、
; xferscreen の印を 3 (時刻も) にして、その転送を直に呼ぶ。r0〜r7 を壊す
vpush:  sts.l   pr,@-r15
        mov.l   #BACK,r1
        mov.l   #VIMG,r2
        mov.w   #432,r3
vp_l:   mov.l   @r1+,r0
        shll2   r0
        mov.l   r0,@r2
        dt      r3
        bf/s    vp_l
        add     #4,r2
        mov.l   #XMODE,r1
        mov     #3,r0
        mov.l   r0,@r1
        mov.l   #XTICK,r0
        mov.l   @r0,r0
        mov.l   r0,@(8,r1)
        mov.l   #DMA_ST,r1          ; 液晶の DMA が使用中なら空くまで待つ (上限あり)。使用中のままだと「後で」は MAIN 頼みで、受信の間は走らない
        mov.l   #0x40000,r3
vp_w:   mov.l   @r1,r0
        tst     #2,r0
        bf      vp_go
        dt      r3
        bf      vp_w
vp_go:  mov.l   #XS_FLUSH,r0
        jsr     @r0
        nop
        lds.l   @r15+,pr
        rts
        nop
        .pool

; ---- inv (2026-12-19): 裏のバッファを全面反転 (各バイト 6 ドット。各行の 27 バイト目は 4 ドットだけ)。行の境目の控えは全部忘れ、
; 表へ写す行は全部。r0〜r3、r6、r7 を壊す (r4、r5 は残す)
inv:    sts.l   pr,@-r15
        mov.l   #BACK,r1
        mov.w   #432,r3
        mov.l   #0x3f3f3f3f,r2
iv_l:   mov.l   @r1,r0
        xor     r2,r0
        mov.l   r0,@r1
        dt      r3
        bf/s    iv_l
        add     #4,r1
        mov.l   #BACK26,r1
        mov     #64,r3
        mov     #3,r2
iv_f:   mov.b   @r1,r0
        xor     r2,r0
        mov.b   r0,@r1
        dt      r3
        bf/s    iv_f
        add     #27,r1
        mov.l   #INVAL_L,r0
        jsr     @r0
        nop
        mov.l   #VLO_A,r1
        mov     #0,r0
        mov.l   r0,@r1
        mov     #64,r0
        mov.l   r0,@(4,r1)
        lds.l   @r15+,pr
        rts
        nop
        .pool

; ---- raw (2026-12-19): 23 rr 00 / 24 rr 00 の生の行を裏のバッファへ。r4 = 通 (F0)、r2 = rr、r9 = 通の長さ (F0〜F7)
; データは表示のバイト (6 ドット、bit 5 が左) を 7 つずつデータの 6 バイト (7 ビットずつ、上から) に詰めたもの。行は続けて詰める。
; 行数 k = データのビット数 / 162 の切り捨て (送り手はちょうど ceil(162 k / 7) バイト送る)。r0〜r8、r12〜r14 を壊す (r9〜r11 は残す)
raw:    sts.l   pr,@-r15
        mov     r9,r3
        add     #-10,r3             ; データのバイト数
        mov     r3,r5
        shll2   r5
        shll    r5
        sub     r3,r5               ; ビット数 = 7 n
        mov.w   #162,r7
        mov     r7,r8
        mov     #0,r6               ; k
rw_k:   cmp/hs  r8,r5
        bf      rw_k1
        add     #1,r6
        bra     rw_k
        add     r7,r8
rw_k1:  mov     #64,r0
        cmp/hs  r0,r2
        bt      rw_ret              ; rr >= 64
        sub     r2,r0               ; 64 - rr
        cmp/gt  r0,r6
        bf      rw_k2
        mov     r0,r6
rw_k2:  tst     r6,r6
        bt      rw_ret
        mov.l   #VLO,r1             ; 表へ写す行の範囲を広げる
        mov.l   @r1,r0
        cmp/hs  r0,r2
        bt      rw_lo
        mov.l   r2,@r1
rw_lo:  mov     r2,r0
        add     r6,r0               ; rr + k
        mov.l   @(4,r1),r3
        cmp/hs  r0,r3
        bt      rw_hi
        mov.l   r0,@(4,r1)
rw_hi:  mov     r2,r0               ; 行の境目の控えを忘れる (CACHE の印を 0)
        shll2   r0
        shll2   r0
        shll    r0
        mov.l   #CACHE,r1
        add     r0,r1
        mov     r6,r3
        mov     #0,r0
rw_iv:  mov.b   r0,@r1
        dt      r3
        bf/s    rw_iv
        add     #32,r1
        mov     r2,r0               ; 書く先 = BACK + 27 rr
        shll2   r0
        mov     r0,r3
        shll    r0
        shll    r0
        shll    r0
        sub     r3,r0
        sub     r2,r0
        mov.l   #BACK,r12
        add     r0,r12
        mov     r6,r0               ; 終わり = 書く先 + 27 k
        shll2   r0
        mov     r0,r3
        shll    r0
        shll    r0
        shll    r0
        sub     r3,r0
        sub     r6,r0
        mov     r12,r13
        add     r0,r13
        mov     r4,r1
        add     #8,r1               ; データの先頭
        mov     r12,r2
rw_g:   mov     r13,r0
        sub     r2,r0               ; 残りのバイト数
        mov     #7,r3
        cmp/ge  r3,r0
        bf      rw_tail
        bsr     grp
        nop
        bra     rw_g
        add     #7,r2
rw_tail: tst    r0,r0
        bt      rw_ret
        mov     r0,r14              ; 最後の半端: 控えに解いてから写す
        mov.l   #RAWTMP,r2
        bsr     grp
        nop
        mov.l   #RAWTMP,r1
        mov     r13,r2
        sub     r14,r2
rw_t:   mov.b   @r1+,r0
        mov.b   r0,@r2
        dt      r14
        bf/s    rw_t
        add     #1,r2
rw_ret: lds.l   @r15+,pr
        rts
        nop
; grp: データ 6 バイト (r1、進める) → 表示 7 バイト (r2)。r0, r3, r5 を使う
grp:    mov.b   @r1+,r3             ; d0
        mov     r3,r0
        shlr    r0
        mov.b   r0,@r2              ; e0 = d0 >> 1
        mov     r3,r0
        and     #1,r0
        shll2   r0
        shll2   r0
        shll    r0
        mov.b   @r1+,r3             ; d1
        mov     r3,r5
        shlr2   r5
        or      r5,r0
        mov.b   r0,@(1,r2)          ; e1 = (d0 & 1) << 5 | d1 >> 2
        mov     r3,r0
        and     #3,r0
        shll2   r0
        shll2   r0
        mov.b   @r1+,r3             ; d2
        mov     r3,r5
        shlr2   r5
        shlr    r5
        or      r5,r0
        mov.b   r0,@(2,r2)          ; e2 = (d1 & 3) << 4 | d2 >> 3
        mov     r3,r0
        and     #7,r0
        shll2   r0
        shll    r0
        mov.b   @r1+,r3             ; d3
        mov     r3,r5
        shlr2   r5
        shlr2   r5
        or      r5,r0
        mov.b   r0,@(3,r2)          ; e3 = (d2 & 7) << 3 | d3 >> 4
        mov     r3,r0
        and     #15,r0
        shll2   r0
        mov.b   @r1+,r3             ; d4
        mov     r3,r5
        shlr2   r5
        shlr2   r5
        shlr    r5
        or      r5,r0
        mov.b   r0,@(4,r2)          ; e4 = (d3 & 15) << 2 | d4 >> 5
        mov     r3,r0
        and     #31,r0
        shll    r0
        mov.b   @r1+,r3             ; d5
        mov     r3,r5
        shlr2   r5
        shlr2   r5
        shlr2   r5
        or      r5,r0
        mov.b   r0,@(5,r2)          ; e5 = (d4 & 31) << 1 | d5 >> 6
        mov     r3,r0
        and     #63,r0
        rts
        mov.b   r0,@(6,r2)          ; e6 = d5 & 63
        .pool
"""


def _src(text, extra=None):
    text = text.replace('        SGN_INLINE\n', SGN_INLINE.lstrip('\n'))
    env = dict(globals(), **(extra or {}))
    return re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(env[m.group(1)]), text)


STUB_LIMIT = 0x2d2600            # sc8850_romdump.py の DUMP (UF.DUMP_CMD) の手前まで


MSGEND = MSGBUF + MSGMAX - 3


def _qaddrs():
    """QSTUB の入口の番地 (stub からの跳び先 ENQ を決めるため、QSTUB を仮に組む。仮の値は定数の置き場がまとまらないようにばらばらに)。"""
    _, ql = SA.assemble(QSTUB, _src(QSTUB_SRC, dict(DELTA=0x7f000001, SHOW=0x7f000002, INVAL=0x7f000003, TICK_NEXT=0x7f000004,
                                                     RAW_L=0x7f000008, VPUSH_L=0x7f000009, INV_L=0x7f000010)))
    return ql


def _faddrs():
    _, fl = SA.assemble(FASTD_ORG, _src(FASTD_SRC, dict(ENQ_L=0x7f000005, DRAIN_L=0x7f000006, NOTE_FAST=0x7f000007, SYNC_L=0x7f00000a,
                                                         COMMIT_L=0x7f00000b, SHOW_L=0x7f00000c, RAW_L2=0x7f00000d,
                                                         VWR_A=0x7f00000e, VSYNC_A=0x7f00000f, INVAL_L=0x7f000011,
                                                         BACK26=0x7f000012, VLO_A=0x7f000013)))
    return fl


def fastd_addr():
    """(2026-12-19) USB の近道の入口 (sc8850_usbfast.FAST_NOTE に入れる)。"""
    return _faddrs()['fastd']


def fastd_code():
    """(2026-12-19) FASTD_SRC を本番の値で組む。(code, labels)"""
    q0 = _qaddrs()
    assert NOTE_FAST, 'NOTE_FAST (sc8850_notefast.fast_addr()) を先に入れる'
    _, sl = stub(labels=True)
    f0 = _faddrs()
    code, fl = SA.assemble(FASTD_ORG, _src(FASTD_SRC, dict(ENQ_L=q0['enq'], DRAIN_L=q0['drain'], NOTE_FAST=NOTE_FAST, SYNC_L=q0['sync'],
                                                         COMMIT_L=q0['commit'], SHOW_L=sl['show'], RAW_L2=f0['raw'],
                                                         VWR_A=VWR, VSYNC_A=VSYNC, INVAL_L=sl['inval'], BACK26=BACK + 26, VLO_A=VLO)))
    assert FASTD_ORG + len(code) <= FASTD_LIMIT, hex(FASTD_ORG + len(code))
    assert fl == _faddrs()
    return code, fl


def stub(labels=False):
    """つなぎのコード (labels=True: そのラベルの番地も返す。プロファイル用)。"""
    code, labs = SA.assemble(STUB, _src(STUB_SRC, dict(ENQ=_qaddrs()['enq'])))
    assert STUB + len(code) <= STUB_LIMIT, hex(STUB + len(code))
    return (code, labs) if labels else code


def qstub(next_fn):
    """Build 0157: 輪と MAIN の側 (next_fn = 周期の処理の元の呼び先)。(code, labels)"""
    _, sl = stub(labels=True)
    code, ql = SA.assemble(QSTUB, _src(QSTUB_SRC, dict(DELTA=sl['delta'], SHOW=sl['show'], INVAL=sl['inval'], TICK_NEXT=next_fn,
                                                       RAW_L=_faddrs()['raw'], VPUSH_L=_faddrs()['vpush'], INV_L=_faddrs()['inv'])))
    assert ql == _qaddrs()
    assert QSTUB + len(code) <= QSTUB_END, hex(QSTUB + len(code))
    assert ql['enq'] == _qaddrs()['enq']
    return code, ql


def tick_patches(img):
    """Build 0157: QSTUB と、MAIN の周期の処理の定数をその tick へ。img = ほかの改造を全部当てた後の像 (メーターの stub の前につなぐ)。"""
    next_fn = int.from_bytes(img[TICK_LITERAL - BASE:TICK_LITERAL - BASE + 4], 'big')
    assert next_fn == ROM_TICK or 0x2b4000 <= next_fn < 0x2e0000, hex(next_fn)
    code, ql = qstub(next_fn)
    fcode, _ = fastd_code()
    assert all(b == 0xff for b in img[FASTD_ORG - BASE:FASTD_ORG - BASE + len(fcode)]), 'FASTD の場所が空いていない'
    return [(QSTUB - BASE, code), (FASTD_ORG - BASE, fcode), (TICK_LITERAL - BASE, ql['tick'].to_bytes(4, 'big'))]


def tables():
    """HEAD[o] = バイトのドット o..5、TAIL[o] = ドット 0..o-1、FIRST[v] = 6 ドットのバイト v の最初の暗いドット。"""
    head = bytes(0x3f >> o for o in range(8))
    tail = bytes((~(0x3f >> o)) & 0x3f if o else 0 for o in range(8))
    first = bytes(5 - (v.bit_length() - 1) if v else 0 for v in range(64))
    out = head + tail + first                      # 0x50 バイト
    out += bytes(0x60 - len(out))
    out += bytes(head[x % 6] for x in range(161)) + bytes(0x110 - 0x60 - 161)
    out += bytes(tail[x % 6] for x in range(161))
    return out


def map_patch():
    """0x20d09c に置く飛び先 (STUB へ跳ぶ): mov.l @(1,pc),r0 ; jmp @r0 ; nop ; nop ; .long STUB"""
    return bytes.fromhex('d001402b00090009') + STUB.to_bytes(4, 'big')


# 汎用版 (sc8850_build_custom.py --generic): 表示の追加の番地 (20 1n / 21 / 22) は入れず、30 xx xx を USB 書き換えへ渡すだけ。
# 写像関数の先頭 12 バイト (map_patch が上書きする 6 命令) を stub で実行し、純正の続き 0x20d0a8 (add r0,r3) へ戻る。
# r2 は純正の写像関数が使わない (C の呼び出しで壊してよいレジスター)。
MAP_RESUME = MAP_FN + 12
GENERIC_SRC = """
        mov.b   @(5,r4),r0
        cmp/eq  #0x30,r0
        bt      flash
        shll16  r0                  ; ここから 0x20d09e-0x20d0a6 の純正の命令
        mov.l   #0x100000,r1
        mov     r0,r3
        mov.b   @(6,r4),r0
        shll8   r0
        mov.l   #MAP_RESUME,r2
        jmp     @r2
        nop
flash:  mov.l   #FLASH_ENTRY,r1     ; 30 xx xx: USB のフラッシュの更新 (tools/custom/sc8850_usbflash.py)、r4 = メッセージ
        jmp     @r1
        nop
        .pool
"""


def image_patches(img=None, generic=False):
    if img is not None:
        assert img[MAP_FN - BASE:MAP_FN - BASE + 4] == bytes.fromhex('84454028'), 'mapper changed'
        assert img[MAP_FN - BASE:MAP_RESUME - BASE + 2] == bytes.fromhex('84454028d14d6303844640183 30c'.replace(' ', '')), 'mapper changed'
    if generic:
        code, _ = SA.assemble(STUB, _src(GENERIC_SRC))
        return [(STUB - BASE, code), (MAP_FN - BASE, map_patch())]
    return [(STUB - BASE, stub()), (TABLES - BASE, tables()), (MAP_FN - BASE, map_patch())]


# --- 送る側 --------------------------------------------------------------------------------------------------------

def pack(img):
    """img: (64, 160) の bool、True = 暗 -> 1728 バイト。"""
    out = bytearray(ROW * ROWS)
    for y in range(ROWS):
        for x in range(W):
            if img[y][x]:
                out[y * ROW + x // 6] |= 0x20 >> (x % 6)
    return bytes(out)


W_ROW = 160                      # 1 行の見えるドット (27 バイトの行の余りの 2 列は 0 を書く)


def row_dots(buf, y):
    """1728 バイトのバッファーの行 y のドット 0..159、1 = 暗。"""
    return [(buf[y * ROW + x // 6] >> (5 - x % 6)) & 1 for x in range(W_ROW)]


def transitions(dots):
    """色が変わる位置 (行は明で始まる)。"""
    out, c = [], 0
    for x, d in enumerate(dots):
        if d != c:
            out.append(x)
            c = d
    return out


class Bits:
    def __init__(self):
        self.b = []

    def put(self, v, n):
        for k in range(n - 1, -1, -1):
            self.b.append((v >> k) & 1)

    def gamma(self, n):                           # Elias のガンマ符号、n >= 1
        L = n.bit_length() - 1
        self.put(0, L)
        self.put(n, L + 1)

    def sgn(self, d):                             # gamma(|d| + 1)、d = 0 でなければ続けて符号のビット (1 = 負)
        self.gamma(abs(d) + 1)
        if d:
            self.put(1 if d < 0 else 0, 1)

    def bytes7(self):
        b = self.b + [0] * (-len(self.b) % 7)
        return bytes(int(''.join(map(str, b[i:i + 7])), 2) for i in range(0, len(b), 7))


def row_record(t, pt, above):
    """変わり目 t を持つ変わった行の、いちばん安い記録 (pt: 本体の古い行、不明なら None。above:
    新しい上の行、行 0 なら None) をビットの一覧で: 1、モード (2 ビット)、本体。"""
    cands = []
    b = Bits(); b.put(0, 2); b.gamma(len(t) + 1); last = -1
    for p in t:
        b.gamma(p - last); last = p
    cands.append(b.b)
    for mode, ref in ((1, pt), (2, above)):
        if ref is not None and len(ref) == len(t):
            b = Bits(); b.put(mode, 2)
            for p, q in zip(t, ref):
                b.sgn(p - q)
            cands.append(b.b)
    if pt is not None and len(pt) != len(t):
        b = Bits(); b.put(3, 2); b.sgn(len(t) - len(pt)); last = -1
        for k, p in enumerate(t):
            if k < len(pt):
                b.sgn(p - pt[k])
            else:
                b.gamma(p - last)
            last = p
        cands.append(b.b)
    return [1] + min(cands, key=len)


def absolute_record(t):
    """モード 00 の行 (本体が、何を持っていてもまるごと書く)。"""
    b = Bits(); b.put(0, 2); b.gamma(len(t) + 1); last = -1
    for p in t:
        b.gamma(p - last); last = p
    return [1] + b.b


def frame_messages(prev, new, device=0x10, maxdata=120, refresh=()):
    """本体のバッファー `prev` (None = 不明: 全ての行を送る) を `new` に変える 21 / 22 のメッセージ。
    番地 21 rr 00 / 22 rr 00: rr からの行を、データ・バイトのビット列で (各 7 ビット、上位から)。行ごとに
    0 = 変わらない、または 1 + モード (00 絶対、01 古い行から動かす、10 上の行から動かす、11 数の違う
    古い行) + 本体 (tools/custom/sc8850_bitmapfx.py の decode())。最後の通は出し (21)、ほかは出さない (22)。
    `refresh`: 変わらなくてもまるごと (モード 00) 送る行。外から乱されたバッファーが正しく戻るように
    (アプリは 1 コマに 4 行ずつ回す)。変わりなし: 空の 21 を 1 通 (バッファーをもう一度出す)。"""
    T = [transitions(row_dots(new, y)) for y in range(ROWS)]
    P = [transitions(row_dots(prev, y)) for y in range(ROWS)] if prev is not None else None
    recs = []                                     # 変わった行の (行, ビット)
    for y in range(ROWS):
        if P is None or y in refresh:            # 不明なバッファー / refresh: まるごとの行だけ (ほかは何も当てにしない)
            recs.append((y, absolute_record(T[y])))
            continue
        if P is not None and T[y] == P[y]:
            continue
        recs.append((y, row_record(T[y], P[y] if P else None, T[y - 1] if y else None)))
    groups, cur, start, nxt, size = [], [], None, None, 0
    for y, bits in recs:
        gap = y - nxt if cur else 0               # 間の変わらない行: 1 つにつき 0 のビット 1 個
        if cur and size + gap + len(bits) > maxdata * 7:
            groups.append((start, cur))
            cur, size, gap = [], 0, 0
        if not cur:
            start = y
        cur += [0] * gap + bits
        size += gap + len(bits)
        nxt = y + 1
    if cur:
        groups.append((start, cur))
    if not groups:
        groups = [(0, [])]
    msgs = []
    for gi, (r0, bits) in enumerate(groups):
        bb = Bits(); bb.b = bits
        body = [0x21 if gi == len(groups) - 1 else 0x22, r0, 0x00] + list(bb.bytes7())
        sm = sum(body) & 0x7f
        msgs.append(bytes([0xF0, 0x41, device, 0x45, 0x12] + body + [(128 - sm) & 0x7f, 0xF7]))
    return msgs


RAW_BITS = 162                   # (2026-12-19) 生の行 1 行のビット数 (表示の 27 バイト x 6)
# (2026-12-19、エミュの Build 0177) 受信 1 バイト約 28 µs (USB の近道、サブ MCU の受け渡しの床)、境目の復号は新旧の境目 1 つ約 16 µs
# (市松の 1 行 = 新旧 320 個で約 5 ms)、生の行の復号は 1 行約 20 µs
US_BIT, US_TR, US_RAW = 28.0 / 7, 16.0, 20.0
US_INV = 400.0                   # (2026-12-19) 全面反転 (432 ロングの XOR と、控えを忘れた分の行の読み直し) の見積もり


def raw_data(buf, r0, k):
    """23 / 24 のデータ: 行 r0 から k 行の表示のバイトを 7 つずつデータの 6 バイトに詰める (ceil(162 k / 7) バイト)。"""
    bits = []
    for v in buf[r0 * ROW:(r0 + k) * ROW]:
        bits += [(v >> (5 - i)) & 1 for i in range(6)]
    bits += [0] * (-len(bits) % 7)
    return bytes(int(''.join(map(str, bits[i:i + 7])), 2) for i in range(0, len(bits), 7))


def _sx(body, device):
    return bytes([0xF0, 0x41, device, 0x45, 0x12] + body + [(128 - sum(body)) & 0x7f, 0xF7])


def invert(buf):
    """(2026-12-19) 全面反転 (各行 160 ドットだけ、27 バイト目の余りの 2 ドットは 0 のまま)。"""
    out = bytearray(b ^ 0x3f for b in buf)
    for y in range(ROWS):
        out[y * ROW + 26] ^= 0x03
    return bytes(out)


def frame_messages_mixed(prev, new, device=0x10, maxdata=280, refresh=(), rawmax=600, allow_inv=True, stats=None, now=True):
    """(2026-12-19、Build 0177) 21 / 22 の境目の符号と 23 / 24 の生の行を、行ごとに安い方で。境目の通 (22) を先に、生の通 (24) を後に送り、
    最後の通だけ出す (21 / 23)。生の行で終わると、本体は USB の近道 (fastd) でその場で復号して出す (MAIN を待たない)。
    生の行は境目の通より後に書かれるので、そのすぐ下の行は「上の行から」(モード 10) を使わない。
    rawmax: 生の通 1 通のデータの上限 (USB の近道は MSGBUF 0x300 まで。DIN では純正の受け取りを通るので maxdata 程度に)。
    allow_inv (Build 0178): 前のコマを全面反転したものを基準にした符号も作り、見積もりの時間が短い方を使う (最初の通の番地の 3 バイト目の bit 0)。
    stats: dict を渡すと 'inv' (反転を使ったコマの数) を数える。
    now (Build 0178): 全部の通の番地の 3 バイト目の bit 1 を立て、本体に USB の近道でその場で解かせる (境目の通も MAIN を待たない)。
    映像だけを流すとき用。曲に混ぜるときは False (境目の復号は MAIN の周期の処理で、発音の経路の外)。"""
    best = _mixed(prev, new, device, maxdata, refresh, rawmax, False)
    if allow_inv and prev is not None and not refresh:
        alt = _mixed(invert(prev), new, device, maxdata, refresh, rawmax, True)
        if alt[1] < best[1]:
            best = alt
            if stats is not None:
                stats['inv'] = stats.get('inv', 0) + 1
    if now:
        return [m[:7] + bytes([m[7] | 2]) + m[8:-2] + bytes([(m[-2] - 2) & 0x7f, 0xF7]) for m in best[0]]
    return best[0]


def _mixed(prev, new, device, maxdata, refresh, rawmax, inv):
    """(2026-12-19、Build 0177) 21 / 22 の境目の符号と 23 / 24 の生の行を、行ごとに安い方で。境目の通 (22) を先に、生の通 (24) を後に送り、
    最後の通だけ出す (21 / 23)。生の行で終わると、本体は USB の近道 (fastd) でその場で復号して出す (MAIN を待たない)。
    生の行は境目の通より後に書かれるので、そのすぐ下の行は「上の行から」(モード 10) を使わない。
    rawmax: 生の通 1 通のデータの上限 (USB の近道は MSGBUF 0x300 まで。DIN では純正の受け取りを通るので maxdata 程度に)。"""
    T = [transitions(row_dots(new, y)) for y in range(ROWS)]
    P = [transitions(row_dots(prev, y)) for y in range(ROWS)] if prev is not None else None
    kind = {}                                     # 行 → ('raw', None) / ('tr', bits)

    def rec(y, above_ok):
        if P is None or y in refresh:
            return absolute_record(T[y])
        return row_record(T[y], P[y], T[y - 1] if (y and above_ok) else None)
    def cheaper_raw(y, r):                       # 受信 (1 ビット US_BIT) + 復号 (境目は新旧 1 つ US_TR、生は 1 行 US_RAW) の時間で比べる
        nt = len(T[y]) + (len(P[y]) if P is not None and y not in refresh else 0)
        return (RAW_BITS + 2) * US_BIT + US_RAW < len(r) * US_BIT + nt * US_TR
    for y in range(ROWS):
        if P is not None and y not in refresh and T[y] == P[y]:
            continue
        r = rec(y, True)
        kind[y] = ('raw', None) if cheaper_raw(y, r) else ('tr', r)
    for y in range(1, ROWS):                     # 上の行が生なら、上の行からの符号は使えない
        if kind.get(y, ('',))[0] == 'tr' and kind.get(y - 1, ('',))[0] == 'raw':
            r = rec(y, False)
            kind[y] = ('raw', None) if cheaper_raw(y, r) else ('tr', r)
    msgs = []
    groups, cur, start, nxt, size = [], [], None, None, 0
    for y in range(ROWS):
        if kind.get(y, ('',))[0] != 'tr':
            continue
        bits = kind[y][1]
        gap = y - nxt if cur else 0
        if cur and size + gap + len(bits) > maxdata * 7:
            groups.append((start, cur))
            cur, size, gap = [], 0, 0
        if not cur:
            start = y
        cur += [0] * gap + bits
        size += gap + len(bits)
        nxt = y + 1
    if cur:
        groups.append((start, cur))
    for r0, bits in groups:
        bb = Bits(); bb.b = bits
        msgs.append([0x22, r0, 0x00] + list(bb.bytes7()))
    per = max(1, rawmax * 7 // RAW_BITS)         # 1 通の生の行数
    y = 0
    while y < ROWS:
        if kind.get(y, ('',))[0] != 'raw':
            y += 1
            continue
        k = 1
        while y + k < ROWS and k < per and kind.get(y + k, ('',))[0] == 'raw':
            k += 1
        msgs.append([0x24, y, 0x00] + list(raw_data(new, y, k)))
        y += k
    if not msgs:
        msgs = [[0x22, 0, 0]]
    msgs[-1][0] = {0x22: 0x21, 0x24: 0x23}[msgs[-1][0]]
    if inv:
        msgs[0][2] |= 1                          # 最初の通で全面反転
    nt = sum(len(T[y]) + (len(P[y]) if P is not None else 0) for y, (kd, _) in kind.items() if kd == 'tr')
    nraw = sum(1 for kd, _ in kind.values() if kd == 'raw')
    out = [_sx(m, device) for m in msgs]
    est = sum(map(len, out)) * 7 * US_BIT + nt * US_TR + nraw * US_RAW + (US_INV if inv else 0)
    return out, est


def frame_messages_limited(mod, new, fits, device=0x10, maxdata=120, jitter=0, age=None):
    """量に上限のある 1 コマ (送り手だけの工夫、本体の復号は frame_messages と同じ)。
    mod: 本体の今のバッファ (送り手が覚えている写し)、new: 出したい画像、fits(バイト数, 行数) -> bool: 送ってよい量か。
    崩れの大きい行 (違うドット数 x (1 + 待ったコマ数)) から入るだけ送り、残りは本体に古いまま残して次のコマへ回す。
    jitter: 境目の数が同じで、どの境目のずれもこのドット数以内の行は送らない (2 値化の輪郭のちらつきを捨てる)。
    age: 行ごとの待ったコマ数 (64 個のリスト、この関数が書き換える)。
    戻り値: (通のリスト (空 = 何も送らない)、送った後の本体のバッファ)。"""
    if age is None:
        age = [0] * ROWS
    cand = []
    for y in range(ROWS):
        a, b = row_dots(mod, y), row_dots(new, y)
        err = sum(p != q for p, q in zip(a, b))
        if not err:
            age[y] = 0
            continue
        if jitter:
            t, pt = transitions(b), transitions(a)
            if len(t) == len(pt) and all(abs(p - q) <= jitter for p, q in zip(t, pt)):
                continue
        cand.append((err * (1 + age[y]), y))
    cand.sort(reverse=True)

    def build(rows):
        buf = bytearray(mod)
        for y in rows:
            buf[y * ROW:(y + 1) * ROW] = new[y * ROW:(y + 1) * ROW]
        return bytes(buf)

    # 見積もり (行ごとの記録のビット数) で入るだけ選び、正確に符号化して超えたら最後に足した行から外す
    P = [transitions(row_dots(mod, y)) for y in range(ROWS)]
    T = [transitions(row_dots(new, y)) for y in range(ROWS)]
    chosen, bits = [], 0
    for _, y in cand:
        above = (T[y - 1] if (y - 1) in chosen else P[y - 1]) if y else None
        b = len(row_record(T[y], P[y], above))
        lo, hi = min(chosen + [y]), max(chosen + [y])
        est = bits + b + (hi - lo + 1) - len(chosen) - 1          # 間の変わらない行 1 ビットずつ
        nbytes = -(-est // 7)
        if not fits(nbytes + 10 * max(1, -(-nbytes // maxdata)), len(chosen) + 1):
            continue
        chosen.append(y)
        bits += b
    while chosen:
        out = build(chosen)
        msgs = frame_messages(mod, out, device, maxdata)
        if fits(sum(len(m) for m in msgs), len(chosen)):
            break
        chosen.pop()
    if not chosen:
        msgs, out = [], mod
    for y in range(ROWS):
        if y in chosen:
            age[y] = 0
        elif any(c[1] == y for c in cand):
            age[y] += 1
    return msgs, out


class _End(Exception):
    pass


def apply(buf, msg):
    """つなぎが 21 / 22 の 1 通ですることを、SH のコードと 1 歩ずつ同じに (試験用)。"""
    buf = bytearray(buf)
    if msg[5] in (0x21, 0x22, 0x23, 0x24) and msg[7] & 1:   # (2026-12-19) 解く前に全面反転 (FASTD_SRC の inv と同じ)
        buf = bytearray(invert(buf))
    if msg[5] in (0x23, 0x24):                    # (2026-12-19) 生の行 (QSTUB_SRC の raw と同じ)
        data, r0 = msg[8:-2], msg[6]
        k = min(len(data) * 7 // RAW_BITS, max(0, ROWS - r0))
        bits = [(b >> (6 - i)) & 1 for b in data for i in range(7)]
        for j in range(k * ROW):
            buf[r0 * ROW + j] = int(''.join(map(str, bits[6 * j:6 * j + 6])), 2)
        return bytes(buf)
    data = msg[8:-2]
    st = {'k': 0, 'cur': 0, 'left': 0}

    def bit():
        if st['left'] == 0:
            if st['k'] >= len(data):
                raise _End
            st['cur'] = data[st['k']]; st['k'] += 1; st['left'] = 7
        st['left'] -= 1
        return (st['cur'] >> st['left']) & 1

    def gamma():
        L = 0
        while not bit():
            L += 1
            if L > 8:
                raise _End
        v = 1
        for _ in range(L):
            v = v * 2 + bit()
        return v

    def sgn():
        g = gamma() - 1
        if g and bit():
            g = -g
        return g

    def reader(base):
        """buf[base:] の 160 ドットの変わり目の位置、その後はずっと 160。"""
        c = 0
        for x in range(W_ROW):
            d = (buf[base + x // 6] >> (5 - x % 6)) & 1
            if d != c:
                c = d
                yield x
        while True:
            yield W_ROW

    y = msg[6]
    try:
        while y < ROWS:
            if not bit():
                y += 1
                continue
            mode = bit() * 2 + bit()
            row = bytearray(28)
            w = {'x': 0, 'c': 0, 'last': -1}

            def fill(p):
                while w['x'] < p:
                    if w['c']:
                        row[w['x'] // 6] |= 0x20 >> (w['x'] % 6)
                    w['x'] += 1

            def emit(p):
                p = max(p, w['last'] + 1)
                p = min(p, W_ROW)
                fill(p)
                w['c'] ^= 1
                w['last'] = p

            base = y * ROW
            if mode == 0:
                for _ in range(gamma() - 1):
                    emit(w['last'] + gamma())
            elif mode in (1, 2):
                if mode == 2:
                    if y == 0:
                        raise _End
                    base -= ROW
                for q in reader(base):
                    if q >= W_ROW:
                        break
                    emit(q + sgn())
            else:
                cnt = 0
                for q in reader(base):
                    if q >= W_ROW:
                        break
                    cnt += 1
                c = cnt + sgn()
                rd = reader(base)
                for k in range(c):
                    if k < cnt:
                        emit(next(rd) + sgn())
                    else:
                        emit(w['last'] + gamma())
            fill(W_ROW)
            buf[y * ROW:(y + 1) * ROW] = row[:ROW]
            y += 1
    except _End:
        pass
    return bytes(buf)


if __name__ == '__main__':
    import sc8850_splash as SP
    from sc8850_debug_entry import smf
    ap = argparse.ArgumentParser()
    ap.add_argument('--frames', nargs='+', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--fps', type=float, default=0, help='0: DIN が許すかぎり速く')
    ap.add_argument('--loops', type=int, default=1)
    ap.add_argument('--mixed', action='store_true', help='Build 0178 / G0008 からの形 (生の行 23 / 24 と全面反転を混ぜる。2026-12-19)')
    a = ap.parse_args()
    imgs = [pack(SP.load(f)) for f in a.frames]
    ev, t, prev = [], 0.5, None
    for _ in range(a.loops):
        for im in imgs:
            ms = frame_messages_mixed(prev, im) if a.mixed else frame_messages(prev, im)
            t0 = t
            for m in ms:
                ev.append((t, m))
                t += len(m) * 10 / 31250 + 0.001
            if a.fps:
                t = max(t, t0 + 1 / a.fps)
            prev = im
    ev.append((t + 1.0, bytes([0xB0, 0x07, 100])))
    open(a.out, 'wb').write(smf(ev, 'SC-8850 bitmap animation'))
    print(a.out, len(ev) - 1, '通', f'{t - 0.5:.2f} s')
