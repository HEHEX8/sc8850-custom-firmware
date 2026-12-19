#!/usr/bin/env python3
"""Faster bitmap display over MIDI (custom firmware): extra addresses for the display SysEx (Roland model ID 0x45, DT1),
next to the stock ones, so that a part of the picture can be changed and shown at once (animation over DIN).

Stock (unchanged): 10 00 00 text, 10 01 00 16 x 16 dots, 20 0n 00 (n = 0..15) full-screen bitmap pages, shown after
page 15 (tools/custom/sc8850_bitmap_sysex.py). The display buffer is 1728 bytes = 64 rows x 27 bytes, 6 dots per byte (bit 5
= left, 1 = dark); the module shows it for about 4.5 s after the last update, then the play screen returns (a key closes
it at once).

Added:
  20 1n 00  (n = 0..15)  page n (108 bytes) as 20 0n 00, then show at once (any page, not only 15)
  21 rr 00  rows from rr updated from a bit stream, then show
  22 rr 00  the same without showing (for the first messages of a frame that needs several)
  30 xx xx  handed to the USB flash update (tools/custom/sc8850_usbflash.py, FLASH_ENTRY)
Bit stream (Build 0023; replaces the byte-op stream of Builds 0018-0022): the data bytes' 7 bits, high bit first. Per row
0 = unchanged, or 1 + a mode (2 bits) + the row's transitions (dots 0..159 where the colour changes, the row starts light):
  00 absolute: gamma(count + 1), then each as gamma(gap from the last one, starting at -1)
  01 the old row's transitions (same count), each moved by sgn
  10 the new row above's transitions (same count), each moved by sgn
  11 the old row with another count: sgn(count - old count), the old ones moved by sgn, the rest as gaps
gamma(n), n >= 1: Elias gamma; sgn(d): gamma(|d| + 1), then a sign bit (1 = negative) unless d = 0. A row's new
transitions are paired with its old ones as they are decoded and the dots between each pair flipped. Rows' transitions
are kept in DRAM (CACHE: 0xA5, count, up to 30 positions a row; zeroed at boot = unknown, then scanned from the buffer);
10 xx / 20 xx forget them. Bad Apple at 30 fps: about half the bytes of the 0018 stream (heaviest scene 68 kB -> 30 kB
for 7 s); decoding about 4.7 ms a frame there (emulator).

The mapping routine 0x20d09c (address -> handler index, called once from the model 0x45 DT1 path at 0x20cf36 with R4 =
the message) is replaced by a jump to the stub, which maps the stock addresses as before and handles the new ones itself
(returning 18 = "no stock handler"). Showing = what page 15 does in 0x21f084: overlay flag +0x720 bit 2 of the display
work area (*0x1000600)(), then event 0x200 to MAIN through 0x2942.

    local/venv/bin/python tools/custom/sc8850_bitmapfx.py --frames a.png b.png ... --out anim.mid [--fps 8]
The stub is written in tools/custom/sh2asm.py mnemonics (STUB_SRC).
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
FLASH_ENTRY = 0x2dc000          # tools/custom/sc8850_usbflash.py ENTRY
MAP_FN = 0x20d09c
PAGE_COPY = 0x21f084            # (R4 = 108 data bytes, R5 = page): copies into the work area (shows when page 15)
GET_WORK = 0x1000600            # RAM word: pointer to the function returning the display work area
POST_EVENT = 0x2942             # internal ROM: (R4 = event word, R5 = bits)
DIV6, MOD6 = 0x2b5600, 0x2b5500  # x // 6 and x % 6 for x = 0..255 (tools/custom/sc8850_drawfast.py)
TABLES = 0x2d3c00               # tables() below
HEAD, TAIL, FIRST = TABLES, TABLES + 8, TABLES + 16
HEADX, TAILX = TABLES + 0x60, TABLES + 0x110   # by dot 0..160: HEAD[x % 6], TAIL[x % 6]
CACHE = 0x1078000               # DRAM (free above 0x1063a6c, zeroed at boot): 64 rows x 32 B of transitions
SCR_NEW, SCR_OLD, SCR_ABOVE = 0x1078800, 0x1078900, 0x1078a00   # lists: count, then up to 160 positions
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
    """Tiny SH-2 assembler: words, labels for 8-bit (bt/bf) and 12-bit (bra/bsr) branches, a 32-bit literal pool."""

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
        mov     r1,r0               ; 10 xx / 20 xx may draw into the buffer: forget the rows' transitions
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
        mov     r3,r0               ; 10 00 00 text / 10 01 00 dots: the stock handlers 0 / 1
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
        rts                         ; stock pages 20 0n 00: handler 2 + n
        add     #2,r0
page:   mov     #32,r5              ; 20 1n 00: copy page n, show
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
flash:  mov.l   #FLASH_ENTRY,r1     ; 30 xx xx: the USB flash update (tools/custom/sc8850_usbflash.py), r4 = the message
        jmp     @r1
        nop

; ---- 21 rr 00 (show) / 22 rr 00: rows from rr as a bit stream (encoder: frame_messages, reference: apply)
; Mode 00 rows are cleared and drawn whole (a resync point). Other rows' new transitions N come from the stream
; (against the old row's O or the row above's); each N[k] is
; paired with O[k] as it is decoded and the dots between the two are flipped in the display buffer (the colour of a dot
; is the parity of the transitions before it, so flipping between any pairing of O and N, the unpaired ones to the row's
; end, turns O's dots into N's). Rows' transitions are kept in CACHE (DRAM, 32 B a row: 0xA5 when valid, count, up to
; 30 positions); a row without a valid entry is scanned from the buffer.
; registers: r8 show flag, r9 bit buffer (next bit at bit 31), r10 data pointer, r11 data end, r12 bits left in r9,
; r13 row, r14 locals (= r15 after the frame; an aborted decode restores r15 from it)
; in a row: r2 transitions still to decode, r3 the last one, r4 / r5 O's next / end, r6 the reference's next,
; r7 where N's next goes (gamma / sgn use r0, r1; put r0, r1; flip keeps r2-r7)
; locals: 8 O count left (mode 11), 24 mode, 28 row pointer, 32 display buffer, 4 O list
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
        add     #-2,r11             ; end = the checksum byte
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
        tst     r12,r12             ; next bit: 0 = unchanged row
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
        mov     r13,r1              ; row pointer = buffer + 27 y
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
        tst     r13,r13             ; from the row above (none above row 0)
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
m_prev: mov.l   @(4,r14),r6         ; from the old row
m_go:   mov.b   @r6+,r2             ; as many as the reference has, each moved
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
m_abs:  bsr     setup               ; absolute: count + 1, then the gaps; the row is cleared and drawn whole
        nop                         ; (O ignored: right whatever the buffer or the kept transitions hold)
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
m_idx:  bsr     setup               ; the old row with another count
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
m_end:  cmp/hs  r5,r4               ; O's unpaired transitions: flip to the end
        bt      m_fin
        mov.b   @r4+,r1
        extu.b  r1,r1
        mov     #-96,r0
        bsr     flip
        extu.b  r0,r0
        bra     m_end
        nop
m_fin:  mov.l   #SCR_NEW,r1         ; N's count, then keep N
        mov     r7,r0
        sub     r1,r0
        add     #-1,r0
        mov.b   r0,@r1
        mov     r13,r4
        bsr     cache_put
        nop
        bra     rowloop
        add     #1,r13
abort:  mov     r14,r15             ; a broken stream: this row's transitions are no longer known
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

setup:  mov.l   @(4,r14),r4         ; O's positions and end, N empty, last = -1
        mov.b   @r4+,r5
        extu.b  r5,r5
        add     r4,r5
        mov.l   #SCR_NEW,r7
        add     #1,r7
        rts
        mov     #-1,r3

put:    mov     r3,r1               ; the next transition r0: kept above the last one (160 and over: none, not kept),
        add     #1,r1               ; paired with O's next, the dots between them flipped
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
        bf      flip                ; O's before N's: flip [r1, r0)
        xor     r0,r1
        xor     r1,r0
        xor     r0,r1
        bra     flip
        nop
pu_alone: mov   r0,r1               ; no O left: flip from here to the end
        mov     #-96,r0
        bra     flip
        extu.b  r0,r0
pu_ret: rts
        nop

flip:   cmp/ge  r0,r1               ; xor dots r1 .. r0 - 1 of the row (keeps r2-r7)
        bt      fl_ret0
        mov.l   r2,@-r15
        mov.l   r3,@-r15
        mov.l   r4,@-r15
        mov.l   #DIV6,r2
        mov.b   @(r0,r2),r3         ; last byte
        mov.l   #TAILX,r4
        mov.b   @(r0,r4),r4         ; its dots before the end
        mov     r1,r0
        mov.b   @(r0,r2),r2         ; first byte
        mov.l   #HEADX,r1
        mov.b   @(r0,r1),r1         ; its dots from the first one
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

getbit: tst     r12,r12             ; -> T = the next bit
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

gamma:  mov     #0,r1               ; -> r0 (Elias gamma, at most 8 leading zeros; bits read inline)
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

sgn:    sts.l   pr,@-r15            ; -> r0 = gamma - 1, negative when a 1 sign bit follows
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

getlist: mov    r4,r0               ; -> r0 = the transitions of row r4: its cache entry, or the row scanned into r5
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
        add     r1,r6               ; the row in the buffer
        mov     #0,r1               ; count
        mov     #0,r2               ; byte
        mov     #0,r3               ; the colour so far, as a byte
        mov     #0x3f,r7            ; dots of the byte still to look at
sc_b:   mov     r2,r0
        cmp/eq  #26,r0
        bf      sc_x
        mov     #0x3c,r0            ; the last byte: dots 156-159 only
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
        mov.b   @(r0,r4),r4         ; the dot within the byte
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

cache_put: mov  r4,r0               ; keep N as row r4's transitions (more than 30: the entry is invalid)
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

inval:  mov.l   r0,@-r15            ; forget every row's transitions (keeps r0-r5)
        mov.l   #CACHE,r6
        mov     #64,r7
        mov     #0,r0
iv_l:   mov.b   r0,@r6
        dt      r7
        bf/s    iv_l
        add     #32,r6
        rts
        mov.l   @r15+,r0

show:   sts.l   pr,@-r15            ; (pr = the caller) flag + event, as 0x21f084 does for page 15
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


# sgn for the hot loop, inline (r0 = the value; r1 used; abort through ab2)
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
        add     #-1,r0              ; |d| (>= 1): the sign bit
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
    """The stub's code (labels=True: also its labels' addresses, for profiling)."""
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
    """HEAD[o] = dots o..5 of a byte, TAIL[o] = dots 0..o-1, FIRST[v] = the first dark dot of a 6-dot byte v."""
    head = bytes(0x3f >> o for o in range(8))
    tail = bytes((~(0x3f >> o)) & 0x3f if o else 0 for o in range(8))
    first = bytes(5 - (v.bit_length() - 1) if v else 0 for v in range(64))
    out = head + tail + first                      # 0x50 bytes
    out += bytes(0x60 - len(out))
    out += bytes(head[x % 6] for x in range(161)) + bytes(0x110 - 0x60 - 161)
    out += bytes(tail[x % 6] for x in range(161))
    return out


def map_patch():
    """0x20d09c: mov.l @(1,pc),r0 ; jmp @r0 ; nop ; nop ; .long STUB"""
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
flash:  mov.l   #FLASH_ENTRY,r1     ; 30 xx xx: the USB flash update (tools/custom/sc8850_usbflash.py), r4 = the message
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


# --- the sender side -----------------------------------------------------------------------------------------------

def pack(img):
    """img: (64, 160) bool, True = dark -> 1728 bytes."""
    out = bytearray(ROW * ROWS)
    for y in range(ROWS):
        for x in range(W):
            if img[y][x]:
                out[y * ROW + x // 6] |= 0x20 >> (x % 6)
    return bytes(out)


W_ROW = 160                      # visible dots a row (the 2 extra columns of the 27-byte row are written as 0)


def row_dots(buf, y):
    """Dots 0..159 of row y of a 1728-byte buffer, 1 = dark."""
    return [(buf[y * ROW + x // 6] >> (5 - x % 6)) & 1 for x in range(W_ROW)]


def transitions(dots):
    """Positions where the colour changes (the row starts light)."""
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

    def gamma(self, n):                           # Elias gamma, n >= 1
        L = n.bit_length() - 1
        self.put(0, L)
        self.put(n, L + 1)

    def sgn(self, d):                             # gamma(|d| + 1), then a sign bit (1 = negative) unless d = 0
        self.gamma(abs(d) + 1)
        if d:
            self.put(1 if d < 0 else 0, 1)

    def bytes7(self):
        b = self.b + [0] * (-len(self.b) % 7)
        return bytes(int(''.join(map(str, b[i:i + 7])), 2) for i in range(0, len(b), 7))


def row_record(t, pt, above):
    """The cheapest record for a changed row with transitions t (pt: the module's old row, None if unknown; above:
    the new row above, None for row 0) as a bit list: 1, mode (2 bits), body."""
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
    """A row in mode 00 (written whole by the module, whatever it held)."""
    b = Bits(); b.put(0, 2); b.gamma(len(t) + 1); last = -1
    for p in t:
        b.gamma(p - last); last = p
    return [1] + b.b


def frame_messages(prev, new, device=0x10, maxdata=120, refresh=()):
    """The 21 / 22 messages that turn the module's buffer `prev` (None = unknown: every row is sent) into `new`.
    Address 21 rr 00 / 22 rr 00: rows from rr, as a bit stream in the data bytes (7 bits each, high bit first); per row
    0 = unchanged, or 1 + mode (00 absolute, 01 moved from the old row, 10 moved from the row above, 11 old row with
    another count) + body (tools/custom/sc8850_bitmapfx.py decode()). The last message shows (21), the others not (22).
    `refresh`: rows sent whole (mode 00) even when unchanged, so that a buffer disturbed from outside comes right again
    (the app cycles 4 rows a frame). No change: one empty 21 (shows the buffer again)."""
    T = [transitions(row_dots(new, y)) for y in range(ROWS)]
    P = [transitions(row_dots(prev, y)) for y in range(ROWS)] if prev is not None else None
    recs = []                                     # (row, bits) of the changed rows
    for y in range(ROWS):
        if P is None or y in refresh:            # unknown buffer / refresh: whole rows only (nothing else is relied on)
            recs.append((y, absolute_record(T[y])))
            continue
        if P is not None and T[y] == P[y]:
            continue
        recs.append((y, row_record(T[y], P[y] if P else None, T[y - 1] if y else None)))
    groups, cur, start, nxt, size = [], [], None, None, 0
    for y, bits in recs:
        gap = y - nxt if cur else 0               # unchanged rows in between: one 0 bit each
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
    """What the stub does with one 21 / 22 message, step for step as the SH code (for tests)."""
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
        """Transition positions of the 160 dots at buf[base:], then 160 forever."""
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
    ap.add_argument('--fps', type=float, default=0, help='0: as fast as DIN allows')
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
    print(a.out, len(ev) - 1, 'messages', f'{t - 0.5:.2f} s')
