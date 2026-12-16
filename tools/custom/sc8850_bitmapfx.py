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
inv_go: sts.l   pr,@-r15
        bsr     inval
        nop
        lds.l   @r15+,pr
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
        bt/s    delta
        mov     #1,r5
        cmp/eq  #0x30,r0
        bt      flash
        cmp/eq  #0x22,r0
        bf      ret18
        mov     #0,r5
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
        mov.l   #GET_WORK,r1
        mov.l   @r1,r1
        jsr     @r1
        nop
        add     #96,r0
        mov.l   r0,@(32,r14)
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
done:   tst     r8,r8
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


def _src(text):
    text = text.replace('        SGN_INLINE\n', SGN_INLINE.lstrip('\n'))
    return re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(globals()[m.group(1)]), text)


def stub(labels=False):
    """The stub's code (labels=True: also its labels' addresses, for profiling)."""
    code, labs = SA.assemble(STUB, _src(STUB_SRC))
    assert STUB + len(code) <= TABLES
    return (code, labs) if labels else code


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


class _End(Exception):
    pass


def apply(buf, msg):
    """What the stub does with one 21 / 22 message, step for step as the SH code (for tests)."""
    buf = bytearray(buf)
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
    a = ap.parse_args()
    imgs = [pack(SP.load(f)) for f in a.frames]
    ev, t, prev = [], 0.5, None
    for _ in range(a.loops):
        for im in imgs:
            ms = frame_messages(prev, im)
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
