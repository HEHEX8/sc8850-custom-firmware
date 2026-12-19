#!/usr/bin/env python3
"""Program-flash update over USB (custom firmware): only the 64 KiB blocks that change are erased and written, from data
staged in DRAM through display SysEx messages, instead of the boot ROM's DIN updater (about 10 minutes for the whole 1 MiB
at 31250 baud, tools/custom/sc8850_make_updater.py). The boot ROM's updater ([F2][EDIT][EXIT][MUTE] at power-on) stays the
way back if anything goes wrong: it is in the SH7016's internal ROM and does not depend on the flash.

Messages: Roland DT1 to model 0x45 (display, as tools/custom/sc8850_bitmapfx.py), address 30 cc 00, any device ID.
The bitmapfx stub hands address 30 xx xx to ENTRY (r4 = the message, from F0). Data bytes are 7-bit; "n septets" is a
number sent high septet first; payloads are packed as the boot ROM's updater packs them (a byte with bit 7 of the next
seven, bit k for byte k, then the seven bytes' low 7 bits).
  30 00 00 [dev]             BEGIN: forget what was staged. dev 1 = データ ROM (R01561945、2 MiB、バス 0xd00000、32 ブロック) に書く
                             (2026-10-21、第 108 回)。無い / 0 ならプログラム ROM。STORE の番地と COMMIT はこの先を使う。
                             データ ROM の WP# は PE8 (プログラム ROM は PE9)。PE8 を上げずに書くと、命令は通っても中身は変わらない (実機)
  30 01 00 off(3) payload    STORE: payload bytes for flash offset off (0-0xFFFFF, even, an even count, not across a
                             64 KiB block); staged as a record (offset, count, bytes) in DRAM STAGE..STAGE_END. No reply.
  30 02 00                   STATUS: reply 30 7F 02 version error count(3) sum(5) used(3)
  30 03 00 blk               HASH: reply 30 7F 03 blk + 16 x hash(5), one per 4 KiB page of block blk (0-15 プログラム ROM、
                             32-63 データ ROM のブロック 0-31): s1 = sum of the
                             page's 2048 big-endian words, s2 = sum of s1 after each word, hash = (s2 << 16 | s1 & 0xFFFF)
                             mod 2^32 (sc8850_usbflash_send.page_hash)
  30 0C 00 [x]                LSPDUMP: the LSP host space 0x000-0x1ff read through its host port into DRAM 0x1064000 (longs), or with a
                             payload byte host address 0 read 512 times (one read waits for the ready bit, about a sample); reply
                             30 7F 0C. Read back with PEEK (tools/firmware/sc8850_lspdump.py). Round 85.
  30 0D 00 (addr(2) word(4))... LSPWRITE: LSP host words written as the stock firmware writes them (address 0x3fff: the
                             word goes to the config register 0x5c0006 instead, e.g. 0x1021 stop, 0x0001 / 0x1001 run); reply 30 7F 0D.
  30 0E 00 / 30 0F 00        METER / COUNTS: handed to tools/custom/sc8850_meterout.py (part levels, input stall counts). Round 93.
  30 11 00 [v]               MAPSET: handed to tools/custom/sc8850_mapcap.py (ALL の INST MAP を v = 1〜4 に、返事 30 7F 11 m)。第 117 回
  30 04 00 count(3) sum(5)   COMMIT: when count and sum (32-bit sum of every record's offset and bytes) match what was
                             staged and no error was seen, write the flash and reboot; otherwise reply STATUS (error 0x10)
Errors (the first one stays until BEGIN): 1 STORE too short, 2 odd / out-of-range offset or count, or across a block,
3 staging area full, 0x10 COMMIT mismatch. Replies go out as DT1 F0 41 10 45 12 30 7F cc ... sum F7 through the MIDI parser
0x258b50 and the output queue 2 (as the #29 fix in tools/custom/sc8850_bugfix2.py): on the hardware at USB Part A.

COMMIT, with interrupts masked and the DMAC stopped: the writer (RAM_SRC) is copied to DRAM RAMCODE and run from there
(the flash cannot be read while it erases or programs). For each block with a record: copy the block to BUF, apply the
records, and if it differs from the flash: clear the lock bits and erase the block (each with the flash WP# pin, port E
bit 9, raised as the boot ROM does at 0x1df8), program every word that is not FFFF (0x40, word, status poll, 0xFF), read
back; up to 3 tries. Then the lock bits of all 16 blocks are set again (the boot ROM's 0x1d4c) and (2026-10-18 から) the
writer shows "* Update complete! *" / "Turn the power off and on again." with the boot ROM's own LCD routines and stops: a
watchdog reset only sends the USB sub-MCU to its loader through INT0 (no real reset), after which USB fails 3-4 times in 10
(local/builds/build75/README.md). Before that the watchdog reset the chip (TCSR watchdog mode, RSTCSR RSTE). The command sequences are those of the boot ROM (0x1e2e erase, 0x1f08 lock clear,
0x1e9c lock set, 0x1f66 word program); CCR = 0 (no cache) and PE9 is an output in the running firmware (emulator).

DRAM (free in the stock firmware and every module: above 0x1063a6c, below the bitmap cache 0x1078000; RAMCODE above it):
VARS 0x1063e00 (magic, count, write pointer, sum, error, +20 書き込む先 0 / 1, +24 その WP# のビット), REPLY 0x1063e40, the parser's items 0x1063f00, the writer's stack below 0x1063c00, STAGE
0x1064000-0x1078000 (80 KiB of records), RAMCODE 0x1079000, BUF 0x1020000 (64 KiB, only during COMMIT: nothing runs then).

    local/venv/bin/python tools/custom/sc8850_usbflash.py      (prints the progpatch lines)
The host side is tools/firmware/sc8850_usbflash_send.py.
"""
import os
import re
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG = 0x2dc000                  # free program flash (0x2da300-0x2dffff is 0xff in the stock image and every module)
ENTRY = ORG                     # the bitmapfx stub jumps here for address 30 xx xx
LIMIT = 0x2df000
VERSION = 1
MAGIC = 0x464c5348              # 'FLSH'
VARS, REPLY, ITEMS, RSTACK = 0x1063e00, 0x1063e40, 0x1063f00, 0x1063c00
METER_CMD = 0x2d7400            # tools/custom/sc8850_meterout.py CMD (commands 14 METER, 15 COUNTS)
DUMP_CMD = 0x2d2600             # tools/custom/sc8850_romdump.py DUMP (command 16、ROM 吸い出し版だけ)
MAPCAP_CMD = 0x2dbd00           # tools/custom/sc8850_mapcap.py mapcmd (command 17、ALL の INST MAP を外から、第 117 回)
STAGE, STAGE_END = 0x1064000, 0x1078000
RAMCODE, RAMCODE_END = 0x1079000, 0x107f000
BUF = 0x1020000
FLASH = 0x200000
DFLASH = 0xd00000               # データ ROM (LH28F160S5、64 KiB x 32、命令はプログラム側の LH28F800 と同じ)
PARSE, QPOST, SETFLAG, FLAGOBJ, FLAGBIT = 0x258b50, 0x25a846, 0x2942, 0xfffff154, 0x4000
PEDR, WP_BIT = 0xffff83b0, 0x0200
DWP_BIT = 0x0100                # データ ROM の WP# は PE8 (起動 ROM の対応チップ表 0x1110: LH28F160 は PEDR bit 8、LH28F800 は bit 9)
WDT_TCSR, WDT_RSTCSR, DMAOR = 0xffff8610, 0xffff8612, 0xffff86b0
GA_BASE = 0x6c0000               # ゲート・アレイ: +0x3a の bit 0 = サブ MCU のリセット (0 で押さえる)
HOLD_100MS = 201500              # dt / bf の繰り返しで約 100 ms (エミュの較正済みの計時で 235000 が 116.6 ms だった)

HANDLER_SRC = '''
entry:      sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov.l   r12,@-r15
            mov.l   r13,@-r15
            mov.l   r14,@-r15
            mov.l   #VARS,r8
            mov     r4,r10
            add     #8,r10              ; data
            mov     r10,r11
scan:       mov.b   @r11+,r0
            cmp/pz  r0
            bt      scan
            add     #-2,r11             ; end = the checksum byte
            mov.b   @(6,r4),r0
            cmp/eq  #0,r0
            bt      c_begin
            cmp/eq  #1,r0
            bt      c_store
            cmp/eq  #2,r0
            bt      c_status_j
            cmp/eq  #3,r0
            bt      c_hash_j
            cmp/eq  #4,r0
            bt      c_commit_j
            cmp/eq  #5,r0
            bt      c_bench_j
            cmp/eq  #6,r0
            bt      c_diag_j
            cmp/eq  #7,r0
            bt      c_reset_j
            cmp/eq  #10,r0
            bt      c_peek_j
            cmp/eq  #11,r0
            bt      c_poke_j
            cmp/eq  #12,r0
            bt      c_lsp_j
            cmp/eq  #13,r0
            bt      c_lspw_j
            cmp/eq  #14,r0
            bt      c_mtr_j
            cmp/eq  #15,r0
            bt      c_mtr_j
            cmp/eq  #17,r0
            bt      c_map_j
            bra     out
            nop
c_mtr_j:    mov.l   #METER_CMD,r0
            jmp     @r0
            nop
c_map_j:    mov.l   #MAPCAP_CMD,r0
            jmp     @r0
            nop
c_diag_j:   mov.l   #DIAG_READ,r0
            jmp     @r0
            nop
c_reset_j:  mov.l   #DIAG_RESET,r0
            jmp     @r0
            nop
c_peek_j:   mov.l   #DIAG_PEEK,r0
            jmp     @r0
            nop
c_poke_j:   mov.l   #DIAG_POKE,r0
            jmp     @r0
            nop
c_lsp_j:    mov.l   #DIAG_LSP,r0
            jmp     @r0
            nop
c_lspw_j:   mov.l   #DIAG_LSPW,r0
            jmp     @r0
            nop
c_bench_j:  mov.l   #BENCH_ORG,r0
            jmp     @r0
            nop
c_status_j: bra     c_status
            nop
c_hash_j:   bra     c_hash
            nop
c_commit_j: bra     c_commit
            nop

; ---- BEGIN
c_begin:    mov     #0,r1               ; 書き込む先: データのバイトが 1 ならデータ ROM
            cmp/hs  r11,r10
            bt      bg_dev
            mov.b   @r10,r0
            cmp/eq  #1,r0
            movt    r1
bg_dev:     mov.l   r1,@(20,r8)
            mov.l   #MAGIC,r0
            mov.l   r0,@r8
            mov     #0,r0
            mov.l   r0,@(4,r8)
            mov.l   r0,@(12,r8)
            mov.l   r0,@(16,r8)
            mov.l   #STAGE,r0
            mov.l   r0,@(8,r8)
            bra     c_status
            nop

; ---- STORE: r9 offset, r12 record, r13 write pointer, r14 byte sum, r7 limit
c_store:    mov.l   @r8,r0
            mov.l   #MAGIC,r1
            cmp/eq  r1,r0
            bf      out_j1
            mov.l   @(16,r8),r0
            tst     r0,r0
            bf      out_j1
            mov     r11,r0
            sub     r10,r0
            mov     #5,r1               ; 3 offset septets + a header byte + a data byte
            cmp/ge  r1,r0
            bt      st_ok
            bra     st_err
            mov     #1,r1
out_j1:     bra     out
            nop
st_ok:      mov.b   @r10+,r9
            shll8   r9
            shlr    r9
            mov.b   @r10+,r0
            or      r0,r9
            shll8   r9
            shlr    r9
            mov.b   @r10+,r0
            or      r0,r9
            mov.l   @(8,r8),r12
            mov     r12,r13
            add     #8,r13
            mov     #0,r14
            mov.l   #STAGE_END,r7
dgrp:       cmp/hs  r11,r10
            bt      ddone
            mov.b   @r10+,r5            ; bit 7 of the next seven
            mov     #7,r6
dbyte:      cmp/hs  r11,r10
            bt      ddone
            mov.b   @r10+,r0
            extu.b  r0,r0
            shlr    r5
            bf      dnb
            or      #0x80,r0
dnb:        cmp/hs  r7,r13
            bt      st_full
            mov.b   r0,@r13
            add     #1,r13
            add     r0,r14
            dt      r6
            bf      dbyte
            bra     dgrp
            nop
st_full:    bra     st_err
            mov     #3,r1
ddone:      mov     r13,r3
            sub     r12,r3
            add     #-8,r3              ; r3 = count
            mov     #2,r1
            cmp/pl  r3
            bf      st_err
            mov     r3,r0
            or      r9,r0
            tst     #1,r0
            bf      st_err
            extu.w  r9,r0               ; within one block
            add     r3,r0
            mov.l   #0x10000,r2
            cmp/hi  r2,r0
            bt      st_err
            mov.l   #0x100000,r2
            mov.l   @(20,r8),r0         ; データ ROM は 2 MiB
            tst     r0,r0
            bt      st_lim
            add     r2,r2
st_lim:     cmp/hs  r2,r9
            bt      st_err
            mov.l   r9,@r12
            mov.l   r3,@(4,r12)
            add     #3,r13
            mov     #-4,r0
            and     r0,r13
            mov.l   r13,@(8,r8)
            mov.l   @(4,r8),r0
            add     #1,r0
            mov.l   r0,@(4,r8)
            mov.l   @(12,r8),r0
            add     r14,r0
            add     r9,r0
            mov.l   r0,@(12,r8)
            bra     out
            nop
st_err:     mov.l   @(16,r8),r0         ; r1 = error, the first one stays
            tst     r0,r0
            bf      st_e1
            mov.l   r1,@(16,r8)
st_e1:      bra     out
            nop

; ---- STATUS
c_status:   mov     #2,r5
            bsr     rbeg
            nop
            mov     #VERSION,r0
            mov.b   r0,@r13
            add     #1,r13
            mov.l   @(16,r8),r0
            and     #0x7f,r0
            mov.b   r0,@r13
            add     #1,r13
            mov.l   @(4,r8),r0
            bsr     put7
            mov     #3,r1
            mov.l   @(12,r8),r0
            bsr     put7
            mov     #5,r1
            mov.l   @(8,r8),r0
            mov.l   #STAGE,r1
            sub     r1,r0
            bsr     put7
            mov     #3,r1
            bra     send
            nop

; ---- HASH
c_hash:     mov     #3,r5
            bsr     rbeg
            nop
            mov.b   @r10,r0
            and     #63,r0
            mov.b   r0,@r13
            add     #1,r13
            tst     #32,r0              ; 32-63: データ ROM のブロック 0-31
            bt      h_prog
            and     #31,r0
            shll16  r0
            mov.l   #DFLASH,r12
            bra     h_base
            add     r0,r12
h_prog:     and     #15,r0
            shll16  r0
            mov.l   #FLASH,r12
            add     r0,r12
h_base:
            mov     #16,r14
hpage:      mov     #0,r9               ; s1
            mov     #0,r10              ; s2
            mov.w   #2048,r11
hword:      mov.w   @r12+,r0
            extu.w  r0,r0
            add     r0,r9
            add     r9,r10
            dt      r11
            bf      hword
            shll16  r10
            extu.w  r9,r9
            or      r9,r10
            mov     r10,r0
            bsr     put7
            mov     #5,r1
            dt      r14
            bf      hpage
            bra     send
            nop

; ---- COMMIT
c_commit:   mov.l   @r8,r0
            mov.l   #MAGIC,r1
            cmp/eq  r1,r0
            bf      cm_bad
            mov.l   @(16,r8),r0
            tst     r0,r0
            bf      cm_bad
            mov     r11,r0
            sub     r10,r0
            cmp/eq  #8,r0
            bf      cm_bad
            bsr     get7
            mov     #3,r1
            mov.l   @(4,r8),r1
            cmp/pl  r1
            bf      cm_bad
            cmp/eq  r1,r0
            bf      cm_bad
            bsr     get7
            mov     #5,r1
            mov.l   @(12,r8),r1
            cmp/eq  r1,r0
            bt      cm_go
cm_bad:     mov.l   @(16,r8),r0
            tst     r0,r0
            bf      cm_st
            mov     #0x10,r0
            mov.l   r0,@(16,r8)
cm_st:      bra     c_status
            nop
cm_go:      stc     sr,r0
            or      #0xf0,r0
            ldc     r0,sr               ; interrupts masked for good: the writer ends in a reset
            mov.l   #DMAOR,r1
            mov     #0,r0
            mov.w   r0,@r1              ; DMAC off (the LCD transfers)
            mov.l   #RAMIMG,r1
            mov.l   #RAMCODE,r2
            mov.l   #RAMLONGS,r3
cm_cp:      mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      cm_cp
            mov.l   #RAMCODE,r0
            jmp     @r0
            nop
            .pool

; ---- r5 = command: the reply's header in REPLY, r13 = where the payload goes
rbeg:       mov.l   #REPLY,r13
            mov     #-16,r0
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

; ---- r0 = value, r1 = septets: written at r13 (high first), r13 advanced; uses r0-r3
put7:       add     r1,r13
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

; ---- r1 = septets read from r10 (advanced) -> r0; uses r1, r2
get7:       mov     #0,r0
g7l:        shll8   r0
            shlr    r0
            mov.b   @r10+,r2
            or      r2,r0
            dt      r1
            bf      g7l
            rts
            nop

; ---- r13 = the payload's end: checksum, F7, parse, post to the output queue
send:       mov.l   #REPLY,r1
            mov     r1,r2
            add     #5,r2
            mov     #0,r3
sn_sum:     cmp/hs  r13,r2
            bt      sn_end
            mov.b   @r2+,r0
            bra     sn_sum
            add     r0,r3
sn_end:     neg     r3,r0
            and     #0x7f,r0
            mov.b   r0,@r13
            mov     #-9,r0
            mov.b   r0,@(1,r13)
            add     #2,r13
            sub     r1,r13
            mov     r1,r4
            mov     r13,r5
            mov.l   #ITEMS,r6
            mov.l   #PARSE,r0
            jsr     @r0
            mov     #0,r7
            exts.w  r0,r8
            mov.l   #ITEMS,r9
sn_post:    cmp/pl  r8
            bf      sn_flag
            mov.l   @r9+,r4
            mov     #2,r5
            mov.l   #QPOST,r0
            jsr     @r0
            nop
            bra     sn_post
            add     #-1,r8
sn_flag:    mov.l   #FLAGOBJ,r4
            mov.w   #FLAGBIT,r5
            mov.l   #SETFLAG,r0
            jsr     @r0
            nop
out:        mov.l   @r15+,r14
            mov.l   @r15+,r13
            mov.l   @r15+,r12
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            mov     #18,r0              ; no stock handler
            .pool
'''

# BENCH (30 05 00 id N(3)): times test `id` & 63 (BENCH_TESTS) over N iterations with interrupts masked (unless flag 4) and (unless id bit 6)
# the DMAC paused, in CPU states from MTU ch2 at phi/1 cascaded into ch1 (both unused by the firmware); reply
# 30 7F 05 id states(5) N(3). The loops are position independent: the DRAM ones run a copy of the same bytes. Entered
# from the handler with its registers saved (r10 = data, r11 = data end); leaves through the handler's `send`.
BENCH_ORG, BENCH_TAB, BENCH_LOOPS, BRAM = 0x2dd000, 0x2dd400, 0x2dd800, 0x107e000
IRAM_T, IRAM_SAVE = 0xfffffb80, 0x107e100        # on-chip RAM borrowed (saved and restored) for the flag-2 tests
TSTR, TCR1, TCR2, TCNT1, TCNT2 = 0xffff8240, 0xffff8280, 0xffff82a0, 0xffff8286, 0xffff82a6
BENCH_SRC = '''
bench:      mov     r11,r0
            sub     r10,r0
            cmp/eq  #4,r0
            bt      b_ok
            mov.l   #H_OUT,r0
            jmp     @r0
            nop
b_ok:       mov.b   @r10+,r9            ; id
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #3,r1
            mov     r0,r11              ; N
            mov     r9,r0
            and     #63,r0
            mov     #BENCH_COUNT,r1     ; an id past the table (a newer host tool) does nothing
            cmp/hs  r1,r0
            bf      b_known
            mov.l   #H_OUT,r0
            jmp     @r0
            nop
b_known:    mov     r0,r1
            shll2   r1
            mov     r1,r2
            shll    r2
            add     r2,r1               ; id x 12
            mov.l   #BENCH_TAB,r0
            add     r0,r1
            mov.l   @r1,r12             ; the loop
            mov.l   @(4,r1),r14         ; its r1
            mov.l   @(8,r1),r0          ; 1: run from DRAM, 2: from on-chip RAM, 4: interrupts left on
            mov     r0,r13              ; (the loops keep r13; copy64 uses r2 / r5)
            stc     sr,r8
            tst     #4,r0
            bf      b_irq
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr               ; masked from here: the on-chip RAM can be borrowed
b_irq:      mov     r13,r0
            tst     #3,r0
            bt      b_flash
            tst     #2,r0
            bt      b_dram
            mov.l   #IRAM_T,r1          ; save the on-chip RAM it takes
            mov.l   #IRAM_SAVE,r2
            mov     #16,r3
b_sv:       mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      b_sv
            mov.l   #IRAM_T,r2
            bra     b_copy
            nop
b_dram:     mov.l   #BRAM,r2
b_copy:     mov     r12,r1
            mov     r2,r12
            mov     #16,r3              ; 64 bytes
b_cp:       mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      b_cp
b_flash:
            mov.l   #DMAOR,r1
            mov.w   @r1,r0
            mov     r0,r7
            mov     r9,r0
            tst     #0x40,r0
            bf      b_dma
            mov     #0,r0
            mov.w   r0,@r1
b_dma:      mov.l   #TSTR,r6
            mov.b   @r6,r0
            and     #0xf9,r0
            mov.b   r0,@r6
            mov.l   #TCR1,r1
            mov     #7,r0               ; ch1 counts ch2's overflows
            mov.b   r0,@r1
            mov.l   #TCR2,r1
            mov     #0,r0               ; ch2 at phi/1, free running
            mov.b   r0,@r1
            mov.l   #TCNT1,r1
            mov.w   r0,@r1
            mov.l   #TCNT2,r1
            mov.w   r0,@r1
            mov     r14,r1
            mov     r11,r3
            mov     r13,r4
            shlr8   r4                  ; the test's parameter (flags >> 8)
            mov.b   @r6,r0
            or      #6,r0
            mov.b   r0,@r6              ; start
            jsr     @r12
            nop
            mov.b   @r6,r0
            and     #0xf9,r0
            mov.b   r0,@r6              ; stop
            mov.l   #TCNT1,r1
            mov.w   @r1,r14
            shll16  r14
            mov.l   #TCNT2,r1
            mov.w   @r1,r0
            extu.w  r0,r0
            or      r0,r14              ; states
            mov.l   #DMAOR,r1
            mov.w   r7,@r1
            mov     r13,r0
            tst     #2,r0
            bt      b_nores
            mov.l   #IRAM_SAVE,r1       ; give the on-chip RAM back
            mov.l   #IRAM_T,r2
            mov     #16,r3
b_rs:       mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      b_rs
b_nores:    ldc     r8,sr
            mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #5,r5
            mov     r9,r0
            mov.b   r0,@r13
            add     #1,r13
            mov     r14,r0
            mov.l   #H_PUT7,r2
            jsr     @r2
            mov     #5,r1
            mov     r11,r0
            mov.l   #H_PUT7,r2
            jsr     @r2
            mov     #3,r1
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
'''

# The timed loops (r1 = the address, r3 = N; each <= 64 bytes, position independent, using r0 r1 r3 only).
BENCH_LOOPS_SRC = {
    'empty': 'l: dt r3\n bf l\n rts\n nop',
    'nop8': 'l: ' + ' nop\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'ldl8': 'l: ' + ' mov.l @r1,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'ldw8': 'l: ' + ' mov.w @r1,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'ldb8': 'l: ' + ' mov.b @r1,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'stl8': 'l: ' + ' mov.l r0,@r1\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'seql8': 'l: ' + ' mov.l @r1+,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'stb8': 'l: ' + ' mov.b r0,@r1\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'stw8': 'l: ' + ' mov.w r0,@r1\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'mull8': 'l: ' + ' mul.l r0,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    # the internal ROM's long copy 0x780 (r0 = bytes <= 64, r1 = to, r2 = from): 64 bytes from r1 + 64 to r1
    'copy64': ' sts.l pr,@-r15\n mov #120,r5\n shll2 r5\n shll2 r5\n mov r1,r2\n add #64,r2\n'
              'l: jsr @r5\n mov #64,r0\n dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop',
    'bra': 'l: dt r3\n bt e\n bra l\n nop\ne: rts\n nop',
    'bsr': ' sts.l pr,@-r15\nl: bsr f\n nop\n dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop\nf: rts\n nop',
    'bfs': 'l: dt r3\n bf/s l\n nop\n rts\n nop',
    # two DRAM rows in turn: r2 = r1 + 64 KiB (another row) / r1 + 64 bytes (the same row)
    'altfar': ' mov #1,r2\n shll16 r2\n add r1,r2\nl: ' + ' mov.l @r1,r0\n mov.l @r2,r0\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    'altnear': ' mov r1,r2\n add #64,r2\nl: ' + ' mov.l @r1,r0\n mov.l @r2,r0\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    'altd': ' mov r1,r2\n add r4,r2\nl: ' + ' mov.l @r1,r0\n mov.l @r2,r0\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    # the USB receive mailbox (r1 = 0x580000): wait for a byte (status bit 0), read it; N bytes, or give up after ~4M polls
    'rxpoll': ' mov #64,r2\n shll16 r2\nl: mov.b @(1,r1),r0\n tst #1,r0\n bf g\n dt r2\n bf l\n rts\n nop\n'
              'g: mov.b @r1,r0\n dt r3\n bf l\n rts\n nop',
    # USB transmit mailbox (r1 = 0x540000): N packets 0F FE 00 00 (cable 0, active sensing), the first byte through the
    # A0 = 1 alias as the firmware's PutUsbMidi does, each byte once status bit 1 (the sub-MCU has not taken the last) clears
    'txpoll': ' sts.l pr,@-r15\n mov #64,r2\n shll16 r2\n'
              'l: bsr w\n nop\n mov #15,r0\n mov.b r0,@(1,r1)\n bsr w\n nop\n mov #-2,r0\n mov.b r0,@r1\n'
              ' bsr w\n nop\n mov #0,r0\n mov.b r0,@r1\n bsr w\n nop\n mov #0,r0\n mov.b r0,@r1\n'
              ' dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop\n'
              'w: mov.b @(1,r1),r0\n tst #2,r0\n bt d\n dt r2\n bf w\nd: rts\n nop',
    # the receive mailbox's byte gaps (r1 = 0x580000, N bytes): per byte the MTU ch2 count since the last one, summed into
    # DIAG + 12 (bytes that start a USB-MIDI packet, status bit 2) or DIAG + 20 (the others), with counts at + 16 / + 24
    'rxgap': ' mov.l r6,@-r15\n mov.l r7,@-r15\n mov.l #0xffff82a6,r4\n mov.l #0x100f00c,r2\n mov #0,r0\n'
             ' mov.l r0,@r2\n mov.l r0,@(4,r2)\n mov.l r0,@(8,r2)\n mov.l r0,@(12,r2)\n mov #64,r6\n shll16 r6\n'
             ' mov.w @r4,r5\n extu.w r5,r5\n'
             'l: mov.b @(1,r1),r0\n tst #1,r0\n bf g\n dt r6\n bf l\n bra x\n nop\n'
             'g: tst #4,r0\n mov.b @r1,r0\n movt r7\n shll2 r7\n shll r7\n add r2,r7\n'
             ' mov.w @r4,r0\n sub r5,r0\n extu.w r0,r0\n add r0,r5\n'
             ' mov.l @r7,r6\n add r0,r6\n mov.l r6,@r7\n mov.l @(4,r7),r6\n add #1,r6\n mov.l r6,@(4,r7)\n'
             ' mov #64,r6\n shll16 r6\n dt r3\n bf l\n'
             'x: mov.l @r15+,r7\n mov.l @r15+,r6\n rts\n nop\n .pool',
    'xpmix': 'l: ' + ' mov.l r0,@r1\n nop\n nop\n nop\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    'altfarw': ' mov #1,r2\n shll16 r2\n add r1,r2\nl: ' + ' mov.l @r1,r0\n mov.l r0,@r2\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    # 2026-10-21: 内蔵 ROM の上のコードの重さ (実機はエミュより約 2 % 遅い、BENCH 16)。r1 = 内蔵 ROM の副作用のない関数、1 周に 4 回呼ぶ
    'rcall': ' sts.l pr,@-r15\nl: ' + ' jsr @r1\n nop\n' * 4 + ' dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop',
    # 内蔵 ROM のコピー 0x780 を r4 バイト (4 の倍数、<= 64): r1 + 64 から r1 へ
    'copyn': ' sts.l pr,@-r15\n mov #120,r5\n shll2 r5\n shll2 r5\n mov r1,r2\n add #64,r2\n'
             'l: jsr @r5\n mov r4,r0\n dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop',
    # 2026-12-18 (Build 0160): DMAC ch0 の自動要求・バースト・ロング単位で r4 ロングを r1 + 0x400 から r1 へ写し、TE を待つ (約 100 万回で諦める)。
    # ch1 (液晶) は DE を一時 0 にして止め、DMAOR の DME を立てて転送し、最後に DME を 0 (ベンチの状態) に戻して ch1 の CHCR を書き戻す
    'dmacp': ' mov.l r6,@-r15\n mov.l r7,@-r15\n mov.l r8,@-r15\n mov.l #0xffff86c0,r5\n mov.l #0xffff86dc,r6\n mov.l @r6,r7\n'
             ' mov #-2,r0\n and r7,r0\n mov.l r0,@r6\n mov.l #0xffff86b0,r2\n mov #1,r0\n mov.w r0,@r2\n'
             'l: mov #4,r0\n shll8 r0\n add r1,r0\n mov.l r0,@r5\n mov.l r1,@(4,r5)\n mov.l r4,@(8,r5)\n'
             ' mov #16,r8\n shll16 r8\n mov.l #0x5431,r0\n mov.l r0,@(12,r5)\n'
             'w: mov.l @(12,r5),r0\n tst #2,r0\n bf d\n dt r8\n bf w\n'
             'd: mov #0,r0\n mov.l r0,@(12,r5)\n dt r3\n bf l\n'
             ' mov #0,r0\n mov.w r0,@r2\n mov.l r7,@r6\n mov.l @r15+,r8\n mov.l @r15+,r7\n rts\n mov.l @r15+,r6\n .pool',
    # 2026-12-18 (Build 0161): r4 ロング (4 の倍数) を r1 + 0x400 から r1 へ、4 つ読んでから 4 つ書く (DRAM の行の切り替えを 4 ロングに 1 回へ)
    'cp4': ' mov.l r6,@-r15\n mov.l r7,@-r15\n mov.l r8,@-r15\n mov.l r3,@-r15\n'
           'l: mov #4,r0\n shll8 r0\n add r1,r0\n mov r1,r2\n mov r4,r8\n shlr2 r8\n'
           'c: mov.l @r0+,r5\n mov.l @r0+,r6\n mov.l @r0+,r7\n mov.l @r0+,r3\n'
           ' mov.l r5,@r2\n mov.l r6,@(4,r2)\n mov.l r7,@(8,r2)\n mov.l r3,@(12,r2)\n dt r8\n bf/s c\n add #16,r2\n'
           ' mov.l @r15,r3\n dt r3\n mov.l r3,@r15\n bf l\n'
           ' add #4,r15\n mov.l @r15+,r8\n mov.l @r15+,r7\n rts\n mov.l @r15+,r6',
    # 同じく 8 つ読んでから 8 つ書く
    'cp8': ' mov.l r6,@-r15\n mov.l r7,@-r15\n mov.l r8,@-r15\n mov.l r9,@-r15\n mov.l r10,@-r15\n mov.l r11,@-r15\n mov.l r12,@-r15\n mov.l r13,@-r15\n mov.l r3,@-r15\n'
           'l: mov #4,r0\n shll8 r0\n add r1,r0\n mov r1,r2\n mov r4,r13\n shlr r13\n shlr2 r13\n'
           'c: mov.l @r0+,r5\n mov.l @r0+,r6\n mov.l @r0+,r7\n mov.l @r0+,r8\n mov.l @r0+,r9\n mov.l @r0+,r10\n mov.l @r0+,r11\n mov.l @r0+,r12\n'
           ' mov.l r5,@r2\n mov.l r6,@(4,r2)\n mov.l r7,@(8,r2)\n mov.l r8,@(12,r2)\n mov.l r9,@(16,r2)\n mov.l r10,@(20,r2)\n mov.l r11,@(24,r2)\n mov.l r12,@(28,r2)\n'
           ' dt r13\n bf/s c\n add #32,r2\n'
           ' mov.l @r15,r3\n dt r3\n mov.l r3,@r15\n bf l\n'
           ' add #4,r15\n mov.l @r15+,r13\n mov.l @r15+,r12\n mov.l @r15+,r11\n mov.l @r15+,r10\n mov.l @r15+,r9\n mov.l @r15+,r8\n mov.l @r15+,r7\n rts\n mov.l @r15+,r6',
    # 同じ 64 バイトを、フラッシュ 0x200000 から r1 へ
    'copyf': ' sts.l pr,@-r15\n mov #120,r5\n shll2 r5\n shll2 r5\n'
             'l: mov #32,r2\n shll16 r2\n jsr @r5\n mov #64,r0\n dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop',
}
DRAM_T = 0x1064000             # the staging area (free outside a flash update)
# id: (loop, address, flags: 1 from DRAM / 2 from on-chip RAM / 4 interrupts on, bits 8- = r4 for the loop; what)
BENCH_TESTS = [
    ('empty', 0, 0, 'loop overhead, code in flash'),
    ('empty', 0, 1, 'loop overhead, code in DRAM'),
    ('nop8', 0, 0, '8 nop, code in flash'),
    ('nop8', 0, 1, '8 nop, code in DRAM'),
    ('ldl8', DRAM_T, 0, '8 DRAM long reads (one address), code in flash'),
    ('ldl8', DRAM_T, 1, '8 DRAM long reads, code in DRAM'),
    ('ldl8', 0x200000, 0, '8 flash long reads, code in flash'),
    ('ldl8', 0xfffff000, 0, '8 on-chip RAM long reads, code in flash'),
    ('ldb8', TSTR, 0, '8 on-chip peripheral byte reads (MTU TSTR)'),
    ('stl8', DRAM_T, 0, '8 DRAM long writes (one address)'),
    ('seql8', DRAM_T, 0, '8 DRAM long reads, sequential (N x 32 bytes, N <= 2560)'),
    ('ldw8', DRAM_T, 0, '8 DRAM word reads'),
    ('ldb8', 0x5c0003, 0, '8 LSP status byte reads (0x5c0003)'),
    ('ldw8', 0xa83910, 0, '8 XP word reads (0xa83910)'),
    ('nop8', 0, 2, '8 nop, code in on-chip RAM'),
    ('ldl8', DRAM_T, 2, '8 DRAM long reads, code in on-chip RAM'),
    ('copy64', DRAM_T, 0, 'internal ROM copy 0x780, 64 bytes DRAM to DRAM'),
    ('bra', 0, 0, 'dt, bt (not taken), bra + nop slot'),
    ('bsr', 0, 0, 'bsr + nop, rts + nop, dt, bf'),
    ('bfs', 0, 0, 'dt, bf/s + nop slot'),
    ('mull8', 0, 0, '8 mul.l'),
    ('ldw8', 0x200000, 0, '8 flash word reads'),
    ('stb8', DRAM_T, 0, '8 DRAM byte writes'),
    ('nop8', 0, 2, '(repeat) 8 nop, code in on-chip RAM'),
    # XP chip 2 (0xa80000), voice 63's pitch destination (0x1200 + 4 x voice): silent while the bench runs, written
    # again by the firmware at that voice's next note-on
    ('stl8', 0xa812fc, 0, '8 XP long writes (voice register)'),
    ('stw8', 0xa812fe, 0, '8 XP word writes (voice register)'),
    ('ldl8', 0xa83910, 0, '8 XP long reads (0xa83910)'),
    ('empty', 0, 4, 'empty loop with interrupts on (time taken by interrupts and other tasks)'),
    ('altfar', DRAM_T, 2, '8 DRAM long reads, two rows in turn, code in on-chip RAM'),
    ('altnear', DRAM_T, 2, '8 DRAM long reads, two addresses of one row in turn, code in on-chip RAM'),
    ('altfarw', DRAM_T, 2, '4 x (DRAM read row A, write row B), code in on-chip RAM'),
    ('altfar', DRAM_T, 0, '8 DRAM long reads, two rows in turn, code in flash'),
    ('ldl8', DRAM_T, 2, '(repeat 15) 8 DRAM long reads one address, code in on-chip RAM'),
    ('altd', DRAM_T, 2 | 0x10000, '8 DRAM long reads, two addresses 0x100 apart in turn, on-chip RAM code'),
    ('altd', DRAM_T, 2 | 0x20000, '8 DRAM long reads, two addresses 0x200 apart in turn, on-chip RAM code'),
    ('altd', DRAM_T, 2 | 0x40000, '8 DRAM long reads, two addresses 0x400 apart in turn, on-chip RAM code'),
    ('altd', DRAM_T, 2 | 0x80000, '8 DRAM long reads, two addresses 0x800 apart in turn, on-chip RAM code'),
    ('altd', DRAM_T, 2 | 0x100000, '8 DRAM long reads, two addresses 0x1000 apart in turn, on-chip RAM code'),
    ('ldl8', 0x107e400, 1, '8 DRAM long reads, code in DRAM 1 KiB above the data'),
    ('ldl8', 0x107e040, 1, '8 DRAM long reads, code in DRAM 64 bytes above the data'),
    ('stl8', 0xa812fc, 2, '8 XP long writes (voice register), code in on-chip RAM'),
    ('stw8', 0xa812fe, 2, '8 XP word writes (voice register), code in on-chip RAM'),
    ('ldl8', 0xa83910, 2, '8 XP long reads, code in on-chip RAM'),
    ('ldw8', 0xa83910, 2, '8 XP word reads, code in on-chip RAM'),
    ('xpmix', 0xa812fc, 2, '4 x (XP long write, 3 nop), code in on-chip RAM'),
    ('rxpoll', 0x580000, 0, 'USB receive mailbox: one byte from the sub-MCU (host floods a SysEx; N = bytes)'),
    ('txpoll', 0x540000, 0, 'USB transmit mailbox: one 4-byte packet to the sub-MCU (active sensing to the host; N = packets)'),
    ('rxgap', 0x580000, 0, 'USB receive mailbox byte gaps by kind into DIAG (host floods; read with 30 06 00)'),
    # 2026-10-21 (Build 0093): 内蔵 ROM の上のコード (発音の処理の 64 %) の重さ。副作用のない関数と、コピー 0x780 の長さ違い
    ('rcall', 0x9468, 0, '4 x call internal ROM 0x9468 (rts, nop)'),
    ('rcall', 0x946c, 0, '4 x call internal ROM 0x946c (5 ALU ops: byte swap)'),
    ('rcall', 0x9478, 0, '4 x call internal ROM 0x9478 (a PC-relative load from the ROM)'),
    ('rcall', 0x948a, 0, '4 x call internal ROM 0x948a (a DRAM byte read)'),
    ('copyn', DRAM_T, 0, 'internal ROM copy 0x780, 0 bytes (call, table jump, return)'),
    ('copyn', DRAM_T, 0x400, 'internal ROM copy 0x780, 4 bytes DRAM to DRAM'),
    ('copyn', DRAM_T, 0x1000, 'internal ROM copy 0x780, 16 bytes DRAM to DRAM'),
    ('copyn', DRAM_T, 0x4000, 'internal ROM copy 0x780, 64 bytes DRAM to DRAM (as 16)'),
    ('copyf', DRAM_T, 0, 'internal ROM copy 0x780, 64 bytes flash to DRAM'),
    ('rcall', 0x9468, 2, '4 x call internal ROM 0x9468, loop in on-chip RAM'),
    ('rcall', 0x946c, 2, '4 x call internal ROM 0x946c, loop in on-chip RAM'),
    # 2026-12-18 (Build 0160): ボイスの状態の写しを DMA に任せられるか (DMA は DMAC を止めた状態から自分で DME を立てる)
    ('dmacp', DRAM_T, 0x3e00, 'DMAC ch0 burst copy 62 longs DRAM to DRAM (0x400 apart), wait for TE, code in flash'),
    # 2026-12-18 (Build 0161): まとめて読み書きする写し (Build 0160 の dmacp 16 ロングと cpucp 2 つは外した: 結果は local/analysis/serv_room/README.md)
    ('cp4', DRAM_T, 0x1000, 'copy 16 longs DRAM to DRAM (0x400 apart), 4 reads then 4 writes, code in flash'),
    ('cp4', DRAM_T, 0x4000, 'copy 64 longs DRAM to DRAM (0x400 apart), 4 reads then 4 writes, code in flash'),
    ('cp8', DRAM_T, 0x4000, 'copy 64 longs DRAM to DRAM (0x400 apart), 8 reads then 8 writes, code in flash'),
    ('cp4', DRAM_T, 0x4002, 'copy 64 longs DRAM to DRAM (0x400 apart), 4 reads then 4 writes, code in on-chip RAM'),
]


def bench_loops():
    out, addrs = b'', {}
    for name, src in BENCH_LOOPS_SRC.items():
        org = BENCH_LOOPS + len(out)
        code, _ = SA.assemble(org, src)
        assert len(code) <= 128, name          # (only loops of 64 bytes or less may run from DRAM / on-chip RAM)
        addrs[name] = org
        out += code + b'\x00\x09' * ((-len(code)) % 64 // 2)
    return out, addrs


def bench_code(hl):
    names = dict(H_OUT=hl['out'], H_GET7=hl['get7'], H_RBEG=hl['rbeg'], H_PUT7=hl['put7'], H_SEND=hl['send'],
                 BENCH_COUNT=len(BENCH_TESTS))
    code, _ = SA.assemble(BENCH_ORG, _src(BENCH_SRC, names))
    assert BENCH_ORG + len(code) <= BENCH_TAB
    loops, addrs = bench_loops()
    tab = b''.join(struct.pack('>III', addrs[l], a, d) for l, a, d, _ in BENCH_TESTS)
    assert len(BENCH_TESTS) <= 64 and BENCH_TAB + len(tab) <= BENCH_LOOPS
    loop_size = {n: len(SA.assemble(0, s)[0]) for n, s in BENCH_LOOPS_SRC.items()}
    assert all(loop_size[l] <= 64 for l, a, f, _ in BENCH_TESTS if f & 3), 'a DRAM / on-chip RAM loop over 64 bytes'
    assert BENCH_LOOPS + len(loops) <= DIAG_ORG
    return [(BENCH_ORG, code), (BENCH_TAB, tab), (BENCH_LOOPS, loops)]


# DIAG: the boot-time program transfer to the USB sub-MCU (0x27607a, called through the literal 0x2761f4 at 0x2761c6)
# timed by MTU ch1/ch2 into DRAM DIAG (not cleared at boot: 0x1004d34-0x1013740 is untouched by the firmware): +0 states,
# +4 'BOOT', +8 boots counted. 30 06 00 replies 30 7F 06 + the 8 longs at DIAG (5 septets each).
DIAG_ORG, DIAG, DIAG_MAGIC = 0x2de000, 0x100f000, 0x424f4f54
LSP_HOST, LSP_DUMP = 0x5c0000, 0x1064000      # 30 0C: the LSP read through its host port into the staging area
BOOT_POOL, BOOT_FN = 0x2761f4, 0x27607a
BOOT_CALL = 0x2de800    # 2026-10-21: tools/custom/sc8850_bootretry.py の WAIT (時間切れとサブ MCU の立ち上げ直しのあと BOOT_FN へ)
DIAG_SRC = '''
boot:       sts.l   pr,@-r15
            mov.l   #TSTR,r1
            mov.b   @r1,r0
            and     #0xf9,r0
            mov.b   r0,@r1
            mov.l   #TCR1,r1
            mov     #7,r0
            mov.b   r0,@r1
            mov.l   #TCR2,r1
            mov     #0,r0
            mov.b   r0,@r1
            mov.l   #TCNT1,r1
            mov.w   r0,@r1
            mov.l   #TCNT2,r1
            mov.w   r0,@r1
            mov.l   #TSTR,r1
            mov.b   @r1,r0
            or      #6,r0
            mov.b   r0,@r1
            mov.l   #BOOT_CALL,r0
            jsr     @r0
            nop
            mov     r0,r7
            mov.l   #TSTR,r1
            mov.b   @r1,r0
            and     #0xf9,r0
            mov.b   r0,@r1
            mov.l   #TCNT1,r1
            mov.w   @r1,r2
            shll16  r2
            mov.l   #TCNT2,r1
            mov.w   @r1,r0
            extu.w  r0,r0
            or      r0,r2
            mov.l   #DIAG,r1
            mov.l   r2,@r1
            mov.l   #DIAG_MAGIC,r0
            mov.l   @(4,r1),r2
            cmp/eq  r0,r2
            bt      b_cnt
            mov     #0,r2
            mov.l   r2,@(8,r1)
            mov.l   r0,@(4,r1)
b_cnt:      mov.l   @(8,r1),r2
            add     #1,r2
            mov.l   r2,@(8,r1)
            mov     r7,r0
            lds.l   @r15+,pr
            rts
            nop
            .pool
dread:      mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #6,r5
            mov.l   #DIAG,r9
            mov     #8,r10
dr_l:       mov.l   @r9+,r0
            mov.l   #H_PUT7,r2
            jsr     @r2
            mov     #5,r1
            dt      r10
            bf      dr_l
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
            .pool

; ---- 30 0A 00 (size, address(5))...: reads with interrupts masked, reply 30 7F 0A value(5)... (size 1 / 2 / 4, zero-extended)
peek:       mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #10,r5
            stc     sr,r8
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr
pk_l:       cmp/hs  r11,r10
            bt      pk_end
            mov.b   @r10+,r9
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #5,r1
            mov     r0,r12
            mov     r9,r0
            cmp/eq  #1,r0
            bf      pk_2
            mov.b   @r12,r0
            bra     pk_put
            extu.b  r0,r0
pk_2:       cmp/eq  #2,r0
            bf      pk_4
            mov.w   @r12,r0
            bra     pk_put
            extu.w  r0,r0
pk_4:       mov.l   @r12,r0
pk_put:     mov.l   #H_PUT7,r2
            jsr     @r2
            mov     #5,r1
            bra     pk_l
            nop
pk_end:     ldc     r8,sr
            mov.l   #H_SEND,r0
            jmp     @r0
            nop

; ---- 30 0B 00 (size, address(5), value(5))...: writes with interrupts masked, reply 30 7F 0B (nothing)
poke:       stc     sr,r8
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr
po_l:       cmp/hs  r11,r10
            bt      po_end
            mov.b   @r10+,r9
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #5,r1
            mov     r0,r12
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #5,r1
            mov     r0,r13
            mov     r9,r0
            cmp/eq  #1,r0
            bf      po_2
            mov     r13,r0
            bra     po_l
            mov.b   r0,@r12
po_2:       cmp/eq  #2,r0
            bf      po_4
            bra     po_l
            mov.w   r13,@r12
po_4:       bra     po_l
            mov.l   r13,@r12
po_end:     ldc     r8,sr
            mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #11,r5
            mov.l   #H_SEND,r0
            jmp     @r0
            nop

; ---- 30 0C 00: the LSP host space 0x000-0x1ff (ring, program) read through the host port (read address 0x5c0009 / 08,
;      data 0x5c0002 / 01 / 00, as the emulator's model) with interrupts masked, to DRAM LSP_DUMP as longs; reply 30 7F 0C.
;      Read it back with peek. Payload byte = mode: 1 = host address 0 read 512 times (each read waits for the ready bit, about
;      one sample: the ring's offsets in turn), 2 tag(5) = poll address 0 until it holds the tag, then 512 reads at descending
;      addresses = one logical ring cell (the one after the tag's) sampled every sample (round 89); polls left at [512].
lspdump:    stc     sr,r8
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr
            mov.l   #LSP_HOST,r1
            mov.l   #LSP_DUMP,r2
            mov     #0,r6               ; r6 = mode: 0 addresses 0-0x1ff, 1 address 0 x 512 (the ring's offsets in turn),
            cmp/hs  r11,r10             ; 2 tag(5): poll address 0 until it holds the tag, then 512 reads at descending
            bt      ld_m                ; addresses (0, 0x7f, 0x7e, ...) = the logical cell after the tag's, every sample
            mov.b   @r10+,r6
ld_m:       mov     r6,r0
            cmp/eq  #2,r0
            bf      ld_s
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #5,r1
            mov     r0,r13
            mov.l   #LSP_HOST,r1        ; (get7 uses r0-r2)
            mov.l   #LSP_DUMP,r2
            mov.w   #8000,r12
ld_f:       bsr     ld_rd
            mov     #0,r0
            cmp/eq  r13,r4
            bt      ld_s
            dt      r12
            bf      ld_f
ld_s:       mov     #0,r3
            mov.w   #0x200,r5
ld_l:       bsr     ld_rd
            mov     r3,r0
            mov.l   r4,@r2
            add     #4,r2
            mov     r6,r0
            cmp/eq  #1,r0
            bt      ld_n
            cmp/eq  #2,r0
            bf      ld_inc
            add     #-1,r3
            mov     r3,r0
            and     #0x7f,r0
            bra     ld_n
            mov     r0,r3
ld_inc:     add     #1,r3
ld_n:       dt      r5
            bf      ld_l
            mov.l   r12,@r2             ; mode 2: polls left (0 = tag not found)
            ldc     r8,sr
            mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #12,r5
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
ld_rd:      mov     r0,r7               ; r4 = the LSP host word at address r0 (waits for 0x5c0003 bit 0, ~one sample)
            shlr8   r0
            mov.b   r0,@(9,r1)
            mov     r7,r0
            mov.b   r0,@(8,r1)
            mov.w   #4000,r7
ld_w:       mov.b   @(3,r1),r0
            tst     #1,r0
            bt      ld_r
            dt      r7
            bf      ld_w
ld_r:       mov.b   @(2,r1),r0
            extu.b  r0,r4
            shll16  r4
            mov.b   @(1,r1),r0
            extu.b  r0,r0
            shll8   r0
            or      r0,r4
            mov.b   @(0,r1),r0
            extu.b  r0,r0
            or      r0,r4
            rts
            nop
            .pool

; ---- 30 0D 00 (address(2), word(4))...: LSP host writes as the stock firmware's 0x2711f8 does them (interrupts masked,
;      0x5c0003 bit 0 clear, data 0x5c0004 / 03 / 02, address 0x5c0001 / 00 - the low address byte commits); reply 30 7F 0D.
;      (Round 85: test programs for the LSP, tools/firmware/sc8850_lspprobe.py.)
lspwrite:   stc     sr,r8
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr
            mov.l   #LSP_HOST,r9
lw_l:       cmp/hs  r11,r10
            bt      lw_end
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #2,r1
            mov     r0,r12
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #4,r1
            mov     r0,r13
            mov.w   #4000,r7
lw_w:       mov.b   @(3,r9),r0
            tst     #1,r0
            bt      lw_go
            dt      r7
            bf      lw_w
lw_go:      mov     r13,r0
            shlr16  r0
            mov.b   r0,@(4,r9)
            mov     r13,r0
            shlr8   r0
            mov.b   r0,@(3,r9)
            mov     r13,r0
            mov.b   r0,@(2,r9)
            mov.w   #0x3fff,r0          ; address 0x3fff: the latched word goes to the config register (0x5c0006)
            cmp/eq  r0,r12
            bf      lw_ad
            mov     #0,r0
            bra     lw_l
            mov.b   r0,@(6,r9)
lw_ad:      mov     r12,r0
            shlr8   r0
            mov.b   r0,@(1,r9)
            mov     r12,r0
            bra     lw_l
            mov.b   r0,@(0,r9)
lw_end:     ldc     r8,sr
            mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #13,r5
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
            .pool

; ---- 30 07 00 [n]: reset the module by the watchdog (as after a flash update)。n があれば、先にサブ MCU を n x 100 ms
; リセットに押さえる (ゲート・アレイ 0x6c003a の bit 0 = 0: USB から離れる。抜き差しと同じ長さにする試験、2026-10-18)
reset:      stc     sr,r0
            or      #0xf0,r0
            ldc     r0,sr
            cmp/hs  r11,r10
            bt      rs_wd
            mov.b   @r10,r2
            extu.b  r2,r2
            tst     r2,r2
            bt      rs_wd
            mov.l   #GA_BASE,r5
            mov     #58,r0
            mov.b   @(r0,r5),r3
            mov     #-2,r1
            and     r1,r3
            mov.b   r3,@(r0,r5)
rs_h:       mov.l   #HOLD_100MS,r4
rs_l:       dt      r4
            bf      rs_l
            dt      r2
            bf      rs_h
rs_wd:      mov.l   #WDT_TCSR,r1
            mov.w   #0x5a00,r0
            mov.w   r0,@r1
            mov.l   #WDT_RSTCSR,r1
            mov.w   #0x5a40,r0
            mov.w   r0,@r1
            mov.l   #WDT_TCSR,r1
            mov.w   #0xa560,r0
            mov.w   r0,@r1
rs_hang:    bra     rs_hang
            nop
'''


def diag_code(hl):
    names = dict(H_RBEG=hl['rbeg'], H_PUT7=hl['put7'], H_SEND=hl['send'], H_GET7=hl['get7'])
    code, labels = SA.assemble(DIAG_ORG, _src(DIAG_SRC, names))
    return code, labels


# Runs from DRAM at RAMCODE with interrupts masked. r8 block, r12 its flash address, r13 tries.
RAM_SRC = '''
ram:        mov.l   #RSTACK,r15
            mov.l   #VARS,r1            ; 書き込む先 (BEGIN): r14 = フラッシュの始まり
            mov.l   @(20,r1),r0
            mov.l   #FLASH,r14
            mov.w   #WP_BIT,r2
            tst     r0,r0
            bt      r_prog
            mov.l   #DFLASH,r14
            mov.w   #DWP_BIT,r2
r_prog:     mov.l   r2,@(24,r1)         ; WP# のビット (wp_on / wp_off が読む)
@@INIT@@            mov     #0,r8
blk:        mov     r14,r12
            mov     r8,r0
            shll16  r0
            add     r0,r12
            mov     r12,r1              ; the block into BUF
            mov.l   #BUF,r2
            mov.w   #16384,r3
cpy:        mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      cpy
            mov.l   #VARS,r1            ; its records
            mov.l   @(4,r1),r9
            mov.l   #STAGE,r10
            mov     #0,r11
ap:         tst     r9,r9
            bt      apd
            mov.l   @r10,r4
            mov.l   @(4,r10),r5
            mov     r10,r6
            add     #8,r6
            mov     r4,r0
            shlr16  r0
            cmp/eq  r8,r0
            bf      apn
            mov     #1,r11
            mov.l   #BUF,r7
            extu.w  r4,r0
            add     r0,r7
            mov     r5,r3
apb:        mov.b   @r6+,r0
            mov.b   r0,@r7
            add     #1,r7
            dt      r3
            bf      apb
apn:        mov     r5,r0
            add     #3,r0
            mov     #-4,r1
            and     r1,r0
            add     #8,r0
            add     r0,r10
            bra     ap
            add     #-1,r9
apd:        tst     r11,r11
            bt      nextblk
            bsr     same
            nop
            bt      nextblk
            mov     #3,r13
try:        bsr     erase
            nop
            bsr     prog
            nop
            bsr     same
            nop
            bt      nextblk
            dt      r13
            bf      try
@@FAIL@@nextblk:    add     #1,r8
@@BAR@@            bsr     nblk
            nop
            cmp/hs  r0,r8
            bt      fin
            bra     blk
            nop
fin:        mov     #0,r8               ; lock every block again (the boot ROM's 0x1d4c)
lk:         mov     r14,r12
            mov     r8,r0
            shll16  r0
            add     r0,r12
            bsr     wp_on
            nop
            mov     #0x60,r0
            mov.w   r0,@r12
            mov     #0x01,r0
            mov.w   r0,@r12
            bsr     poll
            mov     r12,r1
            bsr     done
            mov     r12,r1
            bsr     wp_off
            nop
            add     #1,r8
            bsr     nblk
            nop
            cmp/hs  r0,r8
            bf      lk
@@FINISH@@hang:       bra     hang
            nop
            .pool

; ---- r0 = ブロックの数 (プログラム ROM 16、データ ROM 32)
nblk:       mov.l   #VARS,r1
            mov.l   @(20,r1),r0
            tst     r0,r0
            bt/s    nb_p
            mov     #16,r0
            mov     #32,r0
nb_p:       rts
            nop

; ---- T = BUF equals the block at r12; uses r0-r3
same:       mov     r12,r1
            mov.l   #BUF,r2
            mov.w   #16384,r3
sm:         mov.l   @r1+,r0
            mov.l   @r2+,r7
            cmp/eq  r7,r0
            bf      sm_no
            dt      r3
            bf      sm
            rts
            sett
sm_no:      rts
            clrt

; ---- clear the lock bits, then erase the block at r12
erase:      sts.l   pr,@-r15
            bsr     wp_on
            nop
            mov     #0x60,r0
            mov.w   r0,@r12
            mov.w   #0xd0,r0
            mov.w   r0,@r12
            bsr     poll
            mov     r12,r1
            bsr     done
            mov     r12,r1
            bsr     wp_off
            nop
            bsr     wp_on
            nop
            mov     #0x70,r0
            mov.w   r0,@r12
            bsr     poll
            mov     r12,r1
            mov     #0x20,r0
            mov.w   r0,@r12
            mov.w   #0xd0,r0
            mov.w   r0,@r12
            bsr     poll
            mov     r12,r1
            bsr     done
            mov     r12,r1
            bsr     wp_off
            nop
            lds.l   @r15+,pr
            rts
            nop

; ---- program the words of BUF that are not FFFF into the block at r12
prog:       sts.l   pr,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov     r12,r9
            mov.l   #BUF,r10
            mov.l   #32768,r11
pw:         mov.w   @r10+,r0
            extu.w  r0,r0
            mov.w   #0xffff,r2
            extu.w  r2,r2
            cmp/eq  r2,r0
            bt      pw_next
            mov     #0x40,r2
            mov.w   r2,@r9
            mov.w   r0,@r9
            bsr     poll
            mov     r9,r1
            bsr     done
            mov     r9,r1
pw_next:    add     #2,r9
            dt      r11
            bf      pw
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            lds.l   @r15+,pr
            rts
            nop

; ---- r1 = a flash address: wait for the status's ready bit (bounded); uses r0, r2
poll:       mov.l   #0x4000000,r2
pl:         mov.w   @r1,r0
            tst     #0x80,r0
            bf      pl_ok
            dt      r2
            bf      pl
pl_ok:      rts
            nop

; ---- r1 = a flash address: clear the status after an error bit, back to read array
done:       mov.w   @r1,r0
            tst     #0x3a,r0
            bt      dn_ok
            mov     #0x50,r0
            mov.w   r0,@r1
dn_ok:      mov.w   #0xff,r0
            rts
            mov.w   r0,@r1

wp_on:      mov.l   #VARS,r1
            mov.l   @(24,r1),r2         ; 書き込む先の WP# のビット
            mov.l   #PEDR,r1
            mov.w   @r1,r0
            or      r2,r0
            rts
            mov.w   r0,@r1

wp_off:     mov.l   #VARS,r1
            mov.l   @(24,r1),r2
            mov.l   #PEDR,r1
            mov.w   @r1,r0
            not     r2,r2
            and     r2,r0
            rts
            mov.w   r0,@r1
@@SUBS@@            .pool
'''


# 書き換えの画面 (2026-12-19、sc8850_flashscreen.py): COMMIT の初めに 3 枚 (書き換え中・完了・失敗) をフラッシュの SCREENS から
# RAM の SCRBUF へ写し (この時点ではまだフラッシュを読める)、内蔵 ROM の液晶の関数で「書き換え中」を出す。ブロックを 1 つ終える
# たびに進み具合の棒を VRAM へ直に描く。どれかのブロックが 3 回書いても合わなければ VARS+28 を立て、終わりに「失敗」を出して止まる
# (Build 系列も再起動しない)。合えば「完了」(Build 系列は約 1 秒見せてから再起動)。内蔵 ROM はフラッシュと別なので消去中も呼べる
SCREENS = 0x2d6100              # 3 x 1280 バイト = 0x2d6100〜0x2d7000 (notefix 0x2d6000- の後ろ、ringclear の試し 0x2d7000- の前。純正・開発版・汎用版のどれも 0xff)。
                                # 0x2e0000〜0x2effff はユーザー・メモリー (設定を保存するとファームが消して書く) なので使えない (2026-12-19 に一度置いて、エミュの初期化で消えた)
SCRBUF = 0x107c000              # RAMCODE の中、書き込み部の後ろ
SCR_OK, SCR_NG = SCRBUF + 1280, SCRBUF + 2560
# 転送中・吸い出し中の画面 (2026-12-19、sc8850_xferscreen.py): VARS+32 = 画面の印 (0 なし / 1 転送 / 2 吸い出し)、+36 = 全体の記録の数
# (BEGIN のデータの 2〜4 バイト目、送り手が付ける)、+40 = 最後に受け取った時刻 (内蔵 ROM のミリ秒)
XMODE = VARS + 32
XS_FLUSH = 0x2b4200             # sc8850_xferscreen.ORG (液晶への転送の前のフック。吸い出しの前に直に呼んで画面を出す)
X_TICK, X_DIRTY = 0xfffff004, 0x105eeec
LCD_CMD, LCD_DAT = 0x3740, 0x374c   # 内蔵 ROM: SED1335 へ命令 1 バイト / データ 1 バイト (r4)
BARADDR = 0x1000 + 44 * 20 + 6  # 棒の中身の左上 (VRAM、sc8850_flashscreen の BAR_X0 / BAR_Y0)

SCREEN_INIT = """            bsr     scrinit
            nop
"""
SCREEN_FAIL = """            mov.l   #VARS,r1            ; 3 回とも合わなかった
            mov     #1,r0
            mov.l   r0,@(28,r1)
"""
SCREEN_BAR = """            bsr     bar
            nop
"""
SCREEN_SUBS = """
; ---- 画面: 3 枚を RAM へ写し、液晶を初期化して「書き換え中」を出す
scrinit:    sts.l   pr,@-r15
            mov.l   #SCREENS,r1
            mov.l   #SCRBUF,r2
            mov.w   #960,r3
si_c:       mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      si_c
            mov.l   #VARS,r1
            mov     #0,r0
            mov.l   r0,@(28,r1)
            mov.l   #BOOT_LCD_INIT,r0
            jsr     @r0
            nop
            mov.l   #BOOT_LCD_TEXT,r0   ; 汎用版の終わりの表示と同じ手順 (文字の面を空ける)
            jsr     @r0
            nop
            mov.l   #SCRBUF,r4
            bsr     show
            nop
            mov     #0,r8               ; 棒は転送の続きの 32 ドットから
            bsr     bar
            nop
            lds.l   @r15+,pr
            rts
            nop

; ---- r4 = 1280 バイトの画面を VRAM 0x1000 から送る
show:       sts.l   pr,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov.l   r13,@-r15
            mov     r4,r9
            mov.l   #LCD_CMD,r10
            mov.l   #LCD_DAT,r11
            jsr     @r10                ; CSRW 0x1000
            mov     #0x46,r4
            jsr     @r11
            mov     #0,r4
            jsr     @r11
            mov     #0x10,r4
            jsr     @r10                ; MWRITE
            mov     #0x42,r4
            mov.w   #1280,r13
sh_l:       mov.b   @r9+,r4
            jsr     @r11
            extu.b  r4,r4
            dt      r13
            bf      sh_l
            mov.l   @r15+,r13
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            lds.l   @r15+,pr
            rts
            nop

; ---- 進み具合の棒: r8 ブロックを終えた → 32 + r8 x 32 / ブロックの数 ドットを塗る (8 行)
bar:        sts.l   pr,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov.l   r12,@-r15
            mov.l   r13,@-r15
            mov.l   r14,@-r15
            bsr     nblk
            nop
            mov     r8,r9
            shll    r9                  ; 16 ブロック: 2 ドットずつ (転送の 0〜32 の続きに 32〜64)
            cmp/eq  #32,r0
            bf      b_16
            shlr    r9                  ; 32 ブロック: 1 ドットずつ
b_16:       add     #32,r9
            mov.l   #LCD_CMD,r10
            mov.l   #LCD_DAT,r11
            mov.w   #BARADDR,r12
            mov     #8,r13
b_row:      jsr     @r10                ; CSRW この行の棒の左端
            mov     #0x46,r4
            jsr     @r11
            extu.b  r12,r4
            mov     r12,r4
            jsr     @r11
            shlr8   r4
            jsr     @r10                ; MWRITE
            mov     #0x42,r4
            mov     r9,r14
b_byte:     mov     #8,r0
            cmp/ge  r0,r14
            bf      b_part
            mov     #-1,r4
            jsr     @r11
            extu.b  r4,r4
            bra     b_byte
            add     #-8,r14
b_part:     tst     r14,r14
            bt      b_next
            mov     #0,r0               ; 端の 1 バイト: 左から r14 ドット
b_pl:       shlr    r0
            or      #0x80,r0
            dt      r14
            bf      b_pl
            jsr     @r11
            mov     r0,r4
b_next:     add     #20,r12
            dt      r13
            bf      b_row
            mov.l   @r15+,r14
            mov.l   @r15+,r13
            mov.l   @r15+,r12
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            lds.l   @r15+,pr
            rts
            nop
"""
FINISH_SCREEN_HALT = """            mov.l   #VARS,r1            ; 汎用版の形: 「完了」か「失敗」を出して止まる
            mov.l   @(28,r1),r0
            mov.l   #SCR_OK,r4
            tst     r0,r0
            bt      f_show
            mov.l   #SCR_NG,r4
f_show:     bsr     show
            nop
"""
FINISH_SCREEN_REBOOT_HEAD = """            mov.l   #VARS,r1            ; Build 系列: 失敗なら「失敗」を出して止まる (壊れた像で再起動しない)
            mov.l   @(28,r1),r0
            tst     r0,r0
            bt      f_ok
            mov.l   #SCR_NG,r4
            bsr     show
            nop
            bra     hang
            nop
f_ok:       mov.l   #SCR_OK,r4          ; 「完了」を約 1 秒見せてから再起動
            bsr     show
            nop
            mov.l   #0x800000,r1
f_w:        dt      r1
            bf      f_w
"""


def _screen_src(src, screen):
    """画面の差し込み (screen = False なら印を消すだけ: 2026-12-19 より前の書き込み部とバイト単位で同じ)"""
    parts = dict(INIT=SCREEN_INIT, FAIL=SCREEN_FAIL, BAR=SCREEN_BAR, SUBS=SCREEN_SUBS)
    for k, v in parts.items():
        src = src.replace(f'@@{k}@@', v if screen else '')
    return src


def _src(text, extra=None):
    names = dict(globals(), **(extra or {}))
    return re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(names[m.group(1)]), text)


# 書き込み部の終わり方 (2026-10-18): 汎用版 (改造のない本体) は表示して止まる、Build 系列 (開発機、IC4 の RESET と GP0 の間に
# ショットキー・ダイオードを足してある) はウォッチドッグで再起動する。ダイオードで GP0 (起動 ROM がリセット直後に 0、ファームが
# サブ MCU への送り込みの直前に 1) が M37640 の本当のリセットになり、再起動の後も USB が戻る (local/builds/build77/README.md)。
FINISH_HALT = """            mov.l   #BOOT_LCD_INIT,r0   ; ウォッチドッグで再起動しない (2026-10-18): USB のサブ MCU は INT0 でローダーへ跳ぶだけで
            jsr     @r0                 ; 本当のリセットにならず、3〜4 割で USB が戻らない (local/builds/build75/README.md)。
            nop                         ; 内蔵 ROM の書き換えモードと同じ手順 (画面の初期化 → 文字の画面) で「電源を入れ直す」よう出して止まる
            mov.l   #BOOT_LCD_TEXT,r0
            jsr     @r0
            nop
            mov.l   #BOOT_PRINT,r14
            mov     #0,r4
            mov     #0,r5
            mov.l   #MSG0,r6
            jsr     @r14
            nop
            mov     #0,r4
            mov     #2,r5
            mov.l   #BOOT_COMPLETE,r6
            jsr     @r14
            nop
            mov     #0,r4
            mov     #4,r5
            mov.l   #MSG1,r6
            jsr     @r14
            nop
            mov     #0,r4
            mov     #5,r5
            mov.l   #MSG2,r6
            jsr     @r14
            nop
"""
FINISH_REBOOT = """            mov.l   #WDT_TCSR,r1        ; watchdog reset: TCNT 0, RSTE, watchdog mode, phi/2
            mov.w   #0x5a00,r0
            mov.w   r0,@r1
            mov.l   #WDT_RSTCSR,r1
            mov.w   #0x5a40,r0
            mov.w   r0,@r1
            mov.l   #WDT_TCSR,r1
            mov.w   #0xa560,r0
            mov.w   r0,@r1
"""

FINISH_SCREEN_REBOOT = FINISH_SCREEN_REBOOT_HEAD + FINISH_REBOOT

# 書き込みの後の表示 (内蔵 ROM の関数: 0x24c4 画面の初期化 (起動と同じ、SED1335 を 8 ドット幅・1 行 20 文字に、ロゴも描く)、0x382e 文字の画面へ、0x2470 r4 桁 / r5 行 / r6 文字列、0x17ec "* Update complete! *")
BOOT_LCD_INIT, BOOT_LCD_TEXT, BOOT_PRINT, BOOT_COMPLETE = 0x24c4, 0x382e, 0x2470, 0x17ec
DONE_MSGS = [b'USB Update', b'Turn the power off', b'and on again.']


def ram_code(reboot=False, screen=False):
    """書き込み部 (DRAM で動く)。reboot なら最後にウォッチドッグで再起動 (Build 系列)、でなければ表示して止まり、表示の文字列を後ろに置く (汎用版)。
    screen なら書き換えの画面つき (2026-12-19): 文字列は使わず、SCREENS の 3 枚を出す"""
    if screen:
        src = _screen_src(RAM_SRC, True).replace('@@FINISH@@', FINISH_SCREEN_REBOOT if reboot else FINISH_SCREEN_HALT)
        code, _ = SA.assemble(RAMCODE, _src(src))
        assert RAMCODE + len(code) <= SCRBUF
        return code + b'\x09\x00' * ((-len(code)) % 4 // 2)
    if reboot:
        code, _ = SA.assemble(RAMCODE, _src(_screen_src(RAM_SRC, False).replace('@@FINISH@@', FINISH_REBOOT)))
        assert RAMCODE + len(code) <= RAMCODE_END
        return code + b'\x09\x00' * ((-len(code)) % 4 // 2)
    src = _screen_src(RAM_SRC, False).replace('@@FINISH@@', FINISH_HALT)
    probe, _ = SA.assemble(RAMCODE, _src(src, dict(MSG0=0x7ffffff0, MSG1=0x7ffffff4, MSG2=0x7ffffff8)))
    at, addrs, tail = RAMCODE + len(probe) + (-len(probe)) % 4, [], b''
    for m in DONE_MSGS:
        addrs.append(at + len(tail))
        tail += m + b'\0'
        tail += b'\0' * ((-len(tail)) % 4)
    code, _ = SA.assemble(RAMCODE, _src(src, dict(MSG0=addrs[0], MSG1=addrs[1], MSG2=addrs[2])))
    assert len(code) == len(probe)
    code = code + b'\x09\x00' * ((-len(code)) % 4 // 2) + tail
    assert RAMCODE + len(code) <= RAMCODE_END
    return code


DIAG_READ = DIAG_PEEK = DIAG_POKE = DIAG_RESET = DIAG_LSP = DIAG_LSPW = None   # set below: the address of DIAG_SRC's `dread` (independent of the handler's labels' values)


# 汎用版 (sc8850_build_custom.py --generic) が残す命令: BEGIN / STORE / STATUS / HASH / COMMIT (書き換えだけ)。
# BENCH・DIAG・PEEK / POKE・LSP の読み書き (解析の道具用) と METER / COUNTS (8850SEQ 用) の振り分けと本体、起動計時のフックは入れない。
GENERIC_CMDS = (0, 1, 2, 3, 4)


def handler_src(generic=False, romdump=False, screen=False):
    """振り分けの源。generic なら GENERIC_CMDS 以外の命令の比較と踏み台を消す (知らない命令は今までどおり out へ)。
    romdump なら命令 16 (ROM の吸い出し、tools/custom/sc8850_romdump.py) を DUMP_CMD へ渡す比較と踏み台を足す。
    screen なら転送中・吸い出し中の画面の印を立てる (2026-12-19、sc8850_xferscreen.py)"""
    src = _generic_src() if generic else HANDLER_SRC
    if romdump:
        src, k = re.subn(r'(\n *bra +out\n *nop\n)(c_)', r'\n            cmp/eq  #16,r0\n            bt      c_dump_j\1'
                         r'c_dump_j:   mov.l   #DUMP_CMD,r0\n            jmp     @r0\n            nop\n\2', src, count=1)
        assert k == 1
    if screen:
        src = _xscreen_src(src, romdump)
    return src


X_BEGIN = """            mov     #0,r3               ; 転送の画面: 全体の記録の数 (データの 2〜4 バイト目、無ければ 0 = 画面なし)
            mov     r11,r1
            sub     r10,r1
            mov     #4,r2
            cmp/ge  r2,r1
            bf      bg_nt
            mov     r10,r1
            add     #1,r1
            mov.b   @r1+,r3
            shll8   r3
            shlr    r3
            mov.b   @r1+,r0
            or      r0,r3
            shll8   r3
            shlr    r3
            mov.b   @r1+,r0
            or      r0,r3
bg_nt:      mov.l   r3,@(36,r8)
            mov     r3,r0
            tst     r0,r0
            movt    r0
            xor     #1,r0
            mov.l   r0,@(32,r8)
            bsr     x_touch
            nop
"""
X_TOUCH = """
; ---- 画面の時刻と再描画の印 (r0, r1)
x_touch:    mov.l   #X_TICK,r0
            mov.l   @r0,r0
            mov.l   r0,@(40,r8)
            mov.l   #X_DIRTY,r1
            mov     #1,r0
            rts
            mov.w   r0,@r1
"""
X_STATUS = """c_status:   mov.l   @(16,r8),r0         ; 誤りがあれば転送の画面を下ろす
            tst     r0,r0
            bt      cs_go
            mov     #0,r0
            mov.l   r0,@(32,r8)
            bsr     x_touch
            nop
cs_go:      mov     #2,r5
"""
X_DUMP = """c_dump_j:   mov     #2,r0               ; 吸い出しの画面: 印を立て、フックを直に呼んで出す (命令の間はファームの転送が動かない)
            mov.l   r0,@(32,r8)
            bsr     x_touch
            nop
            mov.l   r4,@-r15
            mov.l   #XS_FLUSH,r0
            jsr     @r0
            nop
            mov.l   @r15+,r4
            mov.l   #DUMP_CMD,r0
"""


def _xscreen_src(src, romdump):
    def sub(old, new):
        nonlocal src
        assert src.count(old) == 1, old
        src = src.replace(old, new)
    sub("bg_dev:     mov.l   r1,@(20,r8)\n", "bg_dev:     mov.l   r1,@(20,r8)\n" + X_BEGIN)
    sub("""            mov.l   r0,@(12,r8)
            bra     out
            nop
st_err:""", """            mov.l   r0,@(12,r8)
            bsr     x_touch
            nop
            bra     out
            nop
st_err:""")
    sub("c_status:   mov     #2,r5\n", X_STATUS)
    sub("\n; ---- HASH\n", X_TOUCH + "\n; ---- HASH\n")
    if romdump:
        sub("c_dump_j:   mov.l   #DUMP_CMD,r0\n", X_DUMP)
    return src


def _generic_src():
    src = HANDLER_SRC
    for n, lab in ((5, 'bench'), (6, 'diag'), (7, 'reset'), (10, 'peek'), (11, 'poke'), (12, 'lsp'), (13, 'lspw'),
                   (14, 'mtr'), (15, 'mtr'), (17, 'map')):
        src, k = re.subn(rf'\n *cmp/eq +#{n},r0\n *bt +c_{lab}_j(?=\n)', '', src)
        assert k == 1, (n, lab)
    src, k = re.subn(r'\nc_(mtr|diag|reset|peek|poke|lsp|lspw|bench|map)_j:.*\n.*\n.*(?=\n)', '', src)
    assert k == 9 and not re.search(r'DIAG_|BENCH_|METER_CMD|MAPCAP_CMD', src)
    return src


def build(generic=False, romdump=False, screen=None):
    """(the flash code: handler + the writer's image, the handler's labels)。書き込み部は Build 系列なら再起動、汎用版なら表示して止まる。
    screen (書き換えの画面) は省くと開発版だけ (汎用版への反映は後で、2026-12-19)"""
    screen = (not generic) if screen is None else screen
    ram = ram_code(reboot=not generic, screen=screen)
    global DIAG_READ, DIAG_PEEK, DIAG_POKE, DIAG_RESET, DIAG_LSP, DIAG_LSPW
    if DIAG_READ is None and not generic:       # the entries' addresses do not depend on the literal values they load
        dl = diag_code(dict(rbeg=0x7ffffff0, put7=0x7ffffff4, send=0x7ffffff8, get7=0x7ffffffc))[1]
        DIAG_READ, DIAG_PEEK, DIAG_POKE, DIAG_RESET, DIAG_LSP, DIAG_LSPW = dl['dread'], dl['peek'], dl['poke'], dl['reset'], dl['lspdump'], dl['lspwrite']
    hsrc = handler_src(generic, romdump, screen)
    probe, _ = SA.assemble(ORG, _src(hsrc, dict(RAMIMG=0x7ffffff0, RAMLONGS=0x7ffffff4)))
    ramimg = (ORG + len(probe) + 3) & ~3
    code, labels = SA.assemble(ORG, _src(hsrc, dict(RAMIMG=ramimg, RAMLONGS=len(ram) // 4)))
    assert len(code) == len(probe)
    code = code + b'\x00\x09' * ((ramimg - ORG - len(code)) // 2) + ram
    assert ORG + len(code) <= LIMIT
    return code, labels


def image_patches(img=None, generic=False, romdump=False, screen=None):
    """screen (書き換えの画面) は省くと開発版だけ (汎用版への反映は後で、2026-12-19)"""
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    screen = (not generic) if screen is None else screen
    code, labels = build(generic, romdump, screen)
    assert labels['entry'] == ENTRY
    assert all(b == 0xff for b in img[ORG - BASE:ORG - BASE + len(code)]), 'usbflash area not free'
    scr = []
    if screen:
        import sc8850_flashscreen as FS
        data = b''.join(FS.screens(open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()))
        assert len(data) == 3 * 1280 and SCREENS + len(data) <= 0x2d7000
        assert all(b == 0xff for b in img[SCREENS - BASE:SCREENS - BASE + len(data)]), 'screen area not free'
        scr = [(SCREENS - BASE, data)]
    if generic:                 # 汎用版: 書き換えの命令だけ (BENCH / DIAG の領域と起動のリテラルは純正のまま)
        return [(ORG - BASE, code)] + scr
    dcode, dlabels = diag_code(labels)
    assert (dlabels['dread'], dlabels['peek'], dlabels['poke'], dlabels['reset'], dlabels['lspdump'], dlabels['lspwrite']) == (DIAG_READ, DIAG_PEEK, DIAG_POKE, DIAG_RESET, DIAG_LSP, DIAG_LSPW)
    assert DIAG_ORG + len(dcode) <= LIMIT
    assert img[BOOT_POOL - BASE:BOOT_POOL - BASE + 4] == BOOT_FN.to_bytes(4, 'big'), 'boot transfer literal moved'
    out = [(ORG - BASE, code)] + [(a - BASE, d) for a, d in bench_code(labels)] + [(DIAG_ORG - BASE, dcode),
          (BOOT_POOL - BASE, dlabels['boot'].to_bytes(4, 'big'))]
    for o, d in out[1:-1]:
        assert all(b == 0xff for b in img[o:o + len(d)]), 'bench / diag area not free'
    return out + scr


# 今の源からは同じバイトに組めない、過去の開発版の書き込み部 (0x2dc000〜0x2dd000 の SHA-1): 画面の初版 (Build 0174 / 0175、2026-12-19)
OLD_WRITERS = {'7997596a315ca3756ed89f8624689d86771a28df', '7997596a315ca3756ed89f8624689d86771a28df'}


def present(img):
    """True when the image carries this writer (what the USB update needs on the module): the full one or the generic one."""
    import hashlib
    if hashlib.sha1(img[ORG - BASE:ORG - BASE + 0x1000]).hexdigest() in OLD_WRITERS:
        return True
    for generic, romdump, screen in [(g, r, c) for g in (False, True) for r in (False, True) for c in (False, True)]:
        if True:
            code, _ = build(generic, romdump, screen)
            if img[ORG - BASE:ORG - BASE + len(code)] == code:
                return True
            # tcbmove (Build 0173 から) は SCRX の TCB を動かし、ここの FLAGOBJ の定数も新しい番地へ直す (2026-12-19)
            for moved in (0x107f644,):
                alt = code.replace(FLAGOBJ.to_bytes(4, 'big'), moved.to_bytes(4, 'big'))
                if alt != code and img[ORG - BASE:ORG - BASE + len(alt)] == alt:
                    return True
    return False


if __name__ == '__main__':
    for off, data in image_patches():
        for k in range(0, len(data), 64):
            print(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
