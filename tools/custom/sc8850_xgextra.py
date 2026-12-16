#!/usr/bin/env python3
"""XG extras (round 69): XG parameters that have no GS counterpart, kept in RAM tables of ours and applied where the firmware
decides a note (the note-on gate 0x2098d4) or builds a voice (PRON's partial copy 0x206da0), as approximations:
  part 08 nn 6D / 6E Velocity Limit Low / High: notes outside the range are dropped like notes outside the Note Limit;
  part 08 nn 69-6C Pitch EG Initial Level / Attack Time / Release Level / Release Time: for tones without a pitch envelope of
    their own, the partial copy gets one (depth 12 semitones at full level: L0 = initial level, T1 = attack time, L1-L3 = 0,
    T2-T4 = 0, L4 = release level, T5 = release time; the times index the firmware's TIME table at v / 2: 2 ms .. 1.9 s);
  #34 fix: part 08 nn 01 / 02 Bank Select MSB / LSB kept per part (the firmware's one shared buffer let a later Program
    Number of another part pick them up), 09 / 0A Detune written into the part's byte directly;
  drum setup 3n rr 01 / 0B / 0C / 0D / 0E / 0F Pitch Fine / Filter Cutoff / Resonance / EG Attack / Decay 1 / Decay 2: added
    to the partial copy's fine tune (+0x11, cents), TVF cutoff (+0x2f) / resonance (+0x30) and, halved, to the TVA times
    T1 / T2 / T3 (+0x5e-0x60, the shape bit kept).
The tables (parts 0x1010900, 8 B per internal part index; drum setups 0x1010c00, 8 setups x 128 keys x 8 B) are set to
their neutral values by XG System On and every GS reset (0x207f88's callers) and guarded by a magic word (0x10108f8): before
the first reset of a session the hooks do nothing, so GS songs are untouched. The part parameters are stored by the
bridge's part branch (tools/custom/sc8850_xgbridge.py), the drum ones by stubs put into the drum setup handler table
0x201a50 in place of the firmware's skip handlers (whose bulk chain skips parameter 0D: bug candidate #36).

    local/venv/bin/python tools/custom/sc8850_xgextra.py [--size] > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_resetfast as RS  # noqa: E402
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_xgbridge as XB  # noqa: E402

BASE = 0x200000
ORG = 0x2d9000                                  # free program flash after the bridge (0x2d8000-)
XTRA_PART, XTRA_DRUM, MAGIC_AT, MAGIC = XB.XTRA_PART, XB.XTRA_DRUM, XB.MAGIC_AT, XB.MAGIC
COPY840, GS_RESET = 0x840, XB.GS_RESET
XG_HI, XG_CAA = XB.XG_HI, XB.XG_CAA
NOTEGATE_AT, NOTEGATE_OLD = 0x209920, bytes.fromhex('904c02ec34238b60904902ec3427895c')   # the Note Limit test of 0x2098d4
NOTEGATE_POOL, NOTEGATE_POOL_OLD = 0x2099bc, bytes.fromhex('03a803a9')                     # its two pool words (read only there)
PRON_POOL = 0x206ea0                            # = 0x840 (the 110-byte partial copy), read only by 0x206db4
GS_RESET_POOLS = (0x20616c, 0x20e848, 0x212f74, 0x21ce24, 0x21cf80, 0x21d7bc)             # 0x207f88's pool words (XG On's two: XB)
DRUM_TABLE = 0x201a50                           # drum setup parameter pp -> handler (4 B each)
DRUM_SKIPS = {0x01: 0x21eeae, 0x0b: 0x21f028, 0x0c: 0x21f034, 0x0d: 0x21f040, 0x0e: 0x21f04c, 0x0f: 0x21f058}
DRUM_CHAIN = {0x21efc0: 0x21eeae, 0x21f070: 0x21f028}   # 'next' pool words of the 00 and 0A handlers (bulk chain)
DRUM_NEXT_02, DRUM_NEXT_END = 0x21eeba, 0x21dd40
PEG_DEPTH = 12000                               # 1/1000 semitone at level 127 (+0x18-19)
# #34: the part handler's Bank / Program worker and Detune worker, replaced at their entries (every way in reaches the entry)
BANK_AT, BANK_OLD, BANK_PROG, BANKBUF = 0x21e3ce, bytes.fromhex('2fe64f22d517d6176351'), 0x21e43c, 0x1052ccc
DETUNE_AT, DETUNE_OLD, DETUNE_NEXT, DETBUF = 0x21e870, bytes.fromhex('d5237ffcd72563517301'), 0x21e8d0, 0x1052cce
XG_PART, XG_IGNORE = 0x1052ca4, 0x20d9f6

SRC = '''
; ===== neutral: the tables to their neutral values, magic set (r0-r3) =====
neutral:    mov.l   #XTRA_PART,r1
            mov.l   #0x017f4040,r2          ; velocity 1-127, PEG 64 64 64 64, no bank pending (#34)
            mov.l   #0x4040ffff,r3
            mov     #64,r0
nl_p:       mov.l   r2,@r1
            mov.l   r3,@(4,r1)
            add     #8,r1
            dt      r0
            bf      nl_p
            mov.l   #XTRA_DRUM,r1
            mov.l   #0x40404040,r3
            mov.w   #2048,r0                ; 8 x 128 x 8 B as longs
nl_d:       mov.l   r3,@r1
            add     #4,r1
            dt      r0
            bf      nl_d
            mov.l   #MAGIC_AT,r1
            mov.l   #MAGIC,r2
            rts
            mov.l   r2,@r1
            .pool
gs_wrap:    sts.l   pr,@-r15                ; GS reset: neutral, then the stock reset
            bsr     neutral
            nop
            lds.l   @r15+,pr
            mov.l   #GS_RESET,r0
            jmp     @r0
            nop
xgon_wrap:  sts.l   pr,@-r15                ; XG System On: neutral, then the bridge's init (which does the GS reset)
            bsr     neutral
            nop
            lds.l   @r15+,pr
            mov.l   #XGON_INIT,r0
            jmp     @r0
            nop
            .pool
; ===== vel_gate: r14 part, r4 key, r13 velocity -> r0 = 0 pass / 1 drop (replaces the Note Limit test at 0x209920) =====
vel_gate:   mov.w   #0x3a8,r0
            mov.b   @(r0,r14),r2
            cmp/ge  r2,r4                   ; key >= Note Limit Low
            bf      vg_rej
            mov.w   #0x3a9,r0
            mov.b   @(r0,r14),r2
            cmp/gt  r2,r4                   ; key > Note Limit High
            bt      vg_rej
            mov.l   #MAGIC_AT,r1
            mov.l   @r1,r1
            mov.l   #MAGIC,r2
            cmp/eq  r2,r1
            bf      vg_ok
            mov.b   @(15,r14),r0            ; internal part index
            extu.b  r0,r0
            shll2   r0
            shll    r0
            mov.l   #XTRA_PART,r1
            add     r0,r1
            mov.b   @r1,r2
            cmp/ge  r2,r13                  ; velocity >= Velocity Limit Low
            bf      vg_rej
            mov.b   @(1,r1),r0
            cmp/gt  r0,r13                  ; velocity > Velocity Limit High
            bt      vg_rej
vg_ok:      rts
            mov     #0,r0
vg_rej:     rts
            mov     #1,r0
            .pool
; ===== pron_copy: in place of 0x840 at 0x206db4 (r0 = 110, r1 = dst, r2 = src, r14 = voice slot); r4 = the copy =====
pron_copy:  sts.l   pr,@-r15
            mov.l   r4,@-r15
            mov.l   r5,@-r15
            mov.l   r6,@-r15
            mov.l   r7,@-r15
            mov.l   #FASTCOPY,r3            ; 2026-10-21: the fast copy of sc8850_resetfast.py (0x840's calling convention)
            jsr     @r3
            nop
            mov.l   #MAGIC_AT,r1
            mov.l   @r1,r1
            mov.l   #MAGIC,r2
            cmp/eq  r2,r1
            bf.far  pc_ret
            mov.w   #0x114,r0
            mov.l   @(r0,r14),r5            ; the part
            mov.b   @(14,r5),r0
            tst     #0x20,r0
            bt.far  pc_part
            and     #7,r0                   ; ドラム: セットアップの番号 (+0x0e の下位ビット、書く側の 3n の n と同じ)。0154 までは (+0x0e >> 1) & 7 で、
                                            ; セットアップ 1 が表 0、2・3 が表 1 … を引いていた (不具合 #45、Build 0155 で直した)
            shll8   r0
            shll2   r0                      ; x 0x400
            mov.l   #XTRA_DRUM,r6
            add     r0,r6
            mov.w   #0x13c,r0
            mov.b   @(r0,r14),r1            ; key
            extu.b  r1,r1
            shll2   r1
            shll    r1
            add     r1,r6                   ; r6 = the key's 8 bytes
            mov.b   @r6,r0                  ; Pitch Fine -> fine tune (cents)
            mov     r0,r1
            add     #-64,r1
            mov     #0x11,r0
            bsr     adj7
            nop
            mov.b   @(1,r6),r0              ; Filter Cutoff -> TVF cutoff。1 倍では鍵によって強すぎ (鍵 35 C33 で 8 kHz −32.8 / MU −15.4 dB)、
            mov     r0,r1                   ; 半分では弱すぎ (鍵 30 C0 で −21 / −36) → 0.75 倍 (2026-10-23)
            add     #-64,r1
            cmp/pl  r1
            bf      cut_dn
            bra     cut_go                  ; 上げる向きは効かせない (MU1000 はもとが上限に近く変わらない。1/4 でも DANCE のハイハットで 16 kHz +6.9 dB)
            mov     #0,r1
cut_dn:     mov     r1,r2
            shar    r2
            shar    r2
            sub     r2,r1
cut_go:     mov     #0x2f,r0
            bsr     adj7
            nop
            mov.b   @(2,r6),r0              ; Filter Resonance -> TVF の減衰 (+0x30: 大きいほど共振が弱い、64 = 自動の表)。XG の値は大きいほど強い →
            mov     #64,r1                  ; 減衰 − (値 − 64) / 2 (2026-10-23 まで値の差をそのまま足していて、レゾナンス 0 で最大の共振になった)
            sub     r0,r1
            shar    r1
            mov     #0x30,r0
            bsr     adj7
            nop
            mov.b   @(3,r6),r0              ; EG Attack -> TVA T1。XG の値は速さ: 大きいほど時間は短い (2026-10-23 まで逆に足していた)。
            mov     #0,r1                   ; MU1000 はドラムのアタックを動かしても変わらない (キック A40 / A20 / スネア A96 で 0.0 dB。8850 は 1/2 で −13 dB、
                                            ; 1/8 でも DANCE のドラムで −2 dB) → 効かせない (2026-10-23)
            mov     #0x5e,r0
            bsr     adjt
            nop
            mov.b   @(4,r6),r0              ; EG Decay 1 -> TVA T2。XG の値は速さ: 大きいほど時間は短い (2026-10-23 まで逆に足していた)
            mov     #64,r1
            sub     r0,r1
            shar    r1
            shar    r1                      ; 1/4 (1/2 では 8850 の方が強く縮んだ: キック D92 で MU1000 89 → 101 ms、8850 119 → 67 ms)
            mov     #0x5f,r0
            bsr     adjt
            nop
            mov.b   @(5,r6),r0              ; EG Decay 2 -> TVA T3。XG の値は速さ: 大きいほど時間は短い (2026-10-23 まで逆に足していた)
            mov     #64,r1
            sub     r0,r1
            shar    r1
            shar    r1                      ; 1/4 (1/2 では 8850 の方が強く縮んだ: キック D92 で MU1000 89 → 101 ms、8850 119 → 67 ms)
            mov     #0x60,r0
            bsr     adjt
            nop
pc_ret:     mov.l   @r15+,r7
            mov.l   @r15+,r6
            mov.l   @r15+,r5
            mov.l   @r15+,r4
            lds.l   @r15+,pr
            rts
            nop
            .pool
pc_part:    mov.b   @(15,r5),r0             ; part: Pitch EG from the part's 8 bytes
            extu.b  r0,r0
            shll2   r0
            shll    r0
            mov.l   #XTRA_PART,r6
            add     r0,r6
            mov.w   #0x4040,r1
            mov.w   @(2,r6),r0
            cmp/eq  r1,r0
            bf      pc_peg
            mov.w   @(4,r6),r0
            cmp/eq  r1,r0
            bt      pc_ret2                 ; all four neutral: nothing to do
pc_peg:     mov     #0x18,r0
            mov.w   @(r0,r4),r0             ; the tone's own pitch envelope depth
            tst     r0,r0
            bf      pc_ret2                 ; it has one: leave it
            mov.w   #PEG_DEPTH,r1
            mov     #0x18,r0
            mov.w   r1,@(r0,r4)
            mov.b   @(2,r6),r0              ; L0 = Initial Level
            mov     r0,r1
            mov     #0x1b,r0
            mov.b   r1,@(r0,r4)
            mov     #64,r1                  ; L1-L3 = 0 (in tune)
            mov     #0x1c,r0
            mov.b   r1,@(r0,r4)
            mov     #0x1d,r0
            mov.b   r1,@(r0,r4)
            mov     #0x1e,r0
            mov.b   r1,@(r0,r4)
            mov.b   @(4,r6),r0              ; L4 = Release Level
            mov     r0,r1
            mov     #0x1f,r0
            mov.b   r1,@(r0,r4)
            mov.b   @(3,r6),r0              ; T1 = Attack Time (TIME table index v / 2: 2 ms .. 1.9 s)
            shlr    r0
            mov     r0,r1
            mov     #0x20,r0
            mov.b   r1,@(r0,r4)
            mov     #0,r1                   ; T2-T4 = at once
            mov     #0x21,r0
            mov.b   r1,@(r0,r4)
            mov     #0x22,r0
            mov.b   r1,@(r0,r4)
            mov     #0x23,r0
            mov.b   r1,@(r0,r4)
            mov.b   @(5,r6),r0              ; T5 = Release Time (v / 2)
            shlr    r0
            mov     r0,r1
            mov     #0x24,r0
            mov.b   r1,@(r0,r4)
pc_ret2:    bra     pc_ret
            nop
            .pool
; adj7: byte at r4 + r0 += r1, clamped 0-127 ; adjt: the same on the low 7 bits, bit 7 kept (r2, r3, r7)
adj7:       add     r4,r0
            mov.b   @r0,r2
            extu.b  r2,r2
            add     r1,r2
            cmp/pz  r2
            bt      a7_1
            mov     #0,r2
a7_1:       mov     #127,r3
            cmp/gt  r3,r2
            bf      a7_2
            mov     r3,r2
a7_2:       rts
            mov.b   r2,@r0
adjt:       add     r4,r0
            mov.b   @r0,r2
            extu.b  r2,r2
            mov     r2,r7
            mov     #-128,r3
            and     r3,r7
            mov     #127,r3
            and     r3,r2
            add     r1,r2
            cmp/pz  r2
            bt      at_1
            mov     #0,r2
at_1:       mov     #127,r3
            cmp/gt  r3,r2
            bf      at_2
            mov     r3,r2
at_2:       or      r7,r2
            rts
            mov.b   r2,@r0
            .pool
; ===== drum setup handlers (r4 = data byte; advance 0x1052caa; r0 = the next handler) =====
d01:        mov     #0,r5
            mov.l   #DRUM_NEXT_02,r6
            bra     dstore
            nop
d0b:        mov     #1,r5
            mov.l   #d0c,r6
            bra     dstore
            nop
d0c:        mov     #2,r5
            mov.l   #d0d,r6
            bra     dstore
            nop
d0d:        mov     #3,r5
            mov.l   #d0e,r6
            bra     dstore
            nop
d0e:        mov     #4,r5
            mov.l   #d0f,r6
            bra     dstore
            nop
d0f:        mov     #5,r5
            mov.l   #DRUM_NEXT_END,r6
dstore:     mov.l   #MAGIC_AT,r1
            mov.l   @r1,r1
            mov.l   #MAGIC,r2
            cmp/eq  r2,r1
            bf      ds_skip
            mov.l   #XG_HI,r1
            mov.b   @r1,r0
            and     #0x0f,r0
            mov     #8,r1
            cmp/hs  r1,r0
            bt      ds_skip                 ; setups 8 and up: the #32 dummy
            shll8   r0
            shll2   r0                      ; setup x 0x400
            mov.l   #XTRA_DRUM,r1
            add     r0,r1
            mov.l   #XG_CAA,r2
            mov.w   @r2,r0
            extu.w  r0,r0
            shlr8   r0                      ; key
            shll2   r0
            shll    r0
            add     r0,r1
            add     r5,r1
            mov     r4,r0
            mov.b   r0,@r1
ds_skip:    mov.l   #XG_CAA,r1
            mov.w   @r1,r3
            add     #1,r3
            mov.w   r3,@r1
            rts
            mov     r6,r0
            .pool
; ===== #34: XG Bank Select MSB / LSB (08 nn 01 / 02) per part instead of the one shared buffer 0x1052ccc =====
; replaces 0x21e3ce (r4 = data byte). 01 / 02 are kept in the part's extras bytes +6 / +7 (0xff = none) and in the stock
; buffer; 03 (Program Number) loads the buffer from the part's own pending values, or from its current bank when none
; (drum part -> 127 / 0, SFX map -> 64 / 0, else 0 / the bank byte +0x39c), then runs the stock program code at 0x21e43c.
bank:       mov.l   #XG_CAA,r5
            mov.w   @r5,r3
            extu.w  r3,r3
            mov     r3,r0
            add     #1,r3
            mov.w   r3,@r5
            and     #0xff,r0
            mov.l   #BANKBUF,r6
            cmp/eq  #1,r0
            bt      bk_msb
            cmp/eq  #2,r0
            bt      bk_lsb
            cmp/eq  #3,r0
            bt      bk_prog
            mov.l   #XG_IGNORE,r0
            rts
            nop
bk_msb:     mov.b   r4,@r6
            bra     bk_keep
            mov     #6,r7
bk_lsb:     mov     r4,r0
            mov.b   r0,@(1,r6)
            mov     #7,r7
bk_keep:    sts.l   pr,@-r15
            bsr     bk_slot                 ; r1 = the part's extras entry, or 0 without the tables
            nop
            lds.l   @r15+,pr
            tst     r1,r1
            bt      bk_next
            mov     r7,r0
            mov.b   r4,@(r0,r1)
bk_next:    mov.l   #bank,r0
            rts
            nop
bk_prog:    sts.l   pr,@-r15
            bsr     bk_slot
            nop
            lds.l   @r15+,pr
            tst     r1,r1
            bt      bk_go                   ; no tables: the stock buffer as it is
            mov.l   #XG_PART,r2
            mov.l   @r2,r2                  ; the part
            mov.b   @(14,r2),r0
            tst     #0x20,r0
            bt      bk_nodrum
            mov     #127,r3                 ; drum: 127 / 0
            bra     bk_cur
            mov     #0,r5
bk_nodrum:  mov.w   #0x415,r0
            mov.b   @(r0,r2),r0
            cmp/eq  #125,r0
            bf      bk_norm
            mov     #64,r3                  ; SFX map: 64 / 0
            bra     bk_cur
            mov     #0,r5
bk_norm:    mov     #0,r3                   ; normal: 0 / the bank byte
            mov.w   #0x39c,r0
            mov.b   @(r0,r2),r5
bk_cur:     mov.b   @(6,r1),r0              ; pending MSB, else the current one
            cmp/eq  #-1,r0
            bt      bk_m
            mov     r0,r3
bk_m:       mov.b   @(7,r1),r0
            cmp/eq  #-1,r0
            bt      bk_l
            mov     r0,r5
bk_l:       mov.b   r3,@r6
            mov     r5,r0
            mov.b   r0,@(1,r6)
            mov     #-1,r0                  ; applied: nothing pending
            mov.b   r0,@(6,r1)
            mov.b   r0,@(7,r1)
bk_go:      mov.l   r14,@-r15               ; the stock prologue of 0x21e3ce, r6 = the buffer, r4 = program
            sts.l   pr,@-r15
            mov.l   #BANK_PROG,r0
            jmp     @r0
            nop
; bk_slot: r1 = XTRA_PART + 8 x the current part's index, 0 when the tables are not set (r0, r2)
bk_slot:    mov.l   #MAGIC_AT,r1
            mov.l   @r1,r1
            mov.l   #MAGIC,r2
            cmp/eq  r2,r1
            bf      bs_none
            mov.l   #XG_PART,r1
            mov.l   @r1,r1
            mov.b   @(15,r1),r0
            extu.b  r0,r0
            shll2   r0
            shll    r0
            mov.l   #XTRA_PART,r1
            rts
            add     r0,r1
bs_none:    rts
            mov     #0,r1
            .pool
; ===== #34: Detune MSB / LSB (08 nn 09 / 0A) written into the part's detune byte +0x3a3 directly (replaces 0x21e870) =====
detune:     mov.l   #XG_CAA,r5
            mov.w   @r5,r3
            extu.w  r3,r3
            mov     r3,r0
            add     #1,r3
            mov.w   r3,@r5
            and     #0xff,r0
            mov     r0,r7
            exts.b  r4,r4
            mov     #15,r1
            cmp/gt  r1,r4
            bf      dt_c
            mov     r1,r4                   ; nibble 0-15 (as the stock code)
dt_c:       mov.l   #XG_PART,r2
            mov.l   @r2,r2
            mov.w   #0x3a3,r0
            add     r0,r2                   ; r2 = &detune
            mov.b   @r2,r3
            extu.b  r3,r3
            mov     r7,r0
            cmp/eq  #9,r0
            bt      dt_msb
            cmp/eq  #10,r0
            bt      dt_lsb
            mov.l   #XG_IGNORE,r0
            rts
            nop
dt_msb:     mov.l   #DETBUF,r1              ; the stock buffer too
            mov.b   r4,@r1
            mov     #15,r1
            and     r1,r3
            shll2   r4
            shll2   r4
            or      r4,r3
            mov.b   r3,@r2
            mov.l   #detune,r0
            rts
            nop
dt_lsb:     mov.l   #DETBUF,r1
            mov     r4,r0
            mov.b   r0,@(1,r1)
            mov     #-16,r1
            and     r1,r3
            or      r4,r3
            mov.b   r3,@r2
            mov.l   #DETUNE_NEXT,r0
            rts
            nop
            .pool
'''


def build():
    xb_image, xb_labels = XB.build()
    assert XB.ORG + len(xb_image) <= ORG, 'the bridge grew into the extras area'
    consts = dict(XTRA_PART=XTRA_PART, XTRA_DRUM=XTRA_DRUM, MAGIC_AT=MAGIC_AT, MAGIC=MAGIC, COPY840=COPY840, FASTCOPY=RS.ORG, GS_RESET=GS_RESET,
                  XGON_INIT=xb_labels['xgon_init'], XG_HI=XG_HI, XG_CAA=XG_CAA, DRUM_NEXT_02=DRUM_NEXT_02, DRUM_NEXT_END=DRUM_NEXT_END,
                  PEG_DEPTH=PEG_DEPTH, BANKBUF=BANKBUF, DETBUF=DETBUF, XG_PART=XG_PART, XG_IGNORE=XG_IGNORE, BANK_PROG=BANK_PROG,
                  DETUNE_NEXT=DETUNE_NEXT)
    names = set(__import__('re').findall(r'#([A-Za-z_]\w*)', SRC)) - set(consts)
    code, labels = SA.assemble(ORG, XB._subst(SRC, dict(consts, **{n: 0x7fff0000 + 4 * i for i, n in enumerate(sorted(names))})))   # distinct placeholders: the pool merges equal literals
    code2, labels2 = SA.assemble(ORG, XB._subst(SRC, dict(consts, **{n: labels[n] for n in names})))
    assert len(code2) == len(code) and labels2 == labels
    return code2, labels


def image_patches(img=None):
    """Patches on the stock image (the bridge's own patches are applied by sc8850_mods.py; ours replace its XG On pool words)."""
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, labels = build()
    L = lambda name: labels[name].to_bytes(4, 'big')
    assert all(b == 0xff for b in rd(ORG, len(code))), 'extras area not free'
    out = [(ORG - BASE, code)]
    assert rd(NOTEGATE_AT, 16) == NOTEGATE_OLD and rd(NOTEGATE_POOL, 4) == NOTEGATE_POOL_OLD
    # mov.l @(0x2099bc),r3 ; jsr @r3 ; nop ; tst r0,r0 ; bf 0x2099ea (r0 != 0: drop) ; nop x 3
    out.append((NOTEGATE_AT - BASE, bytes.fromhex('d326430b000920088b5f') + b'\x00\x09' * 3))
    out.append((NOTEGATE_POOL - BASE, L('vel_gate')))
    assert rd(PRON_POOL, 4) == COPY840.to_bytes(4, 'big')
    out.append((PRON_POOL - BASE, L('pron_copy')))
    for at in GS_RESET_POOLS:
        assert rd(at, 4) == GS_RESET.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, L('gs_wrap')))
    for at in XB.XGON_RESET_POOLS:
        assert rd(at, 4) == GS_RESET.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, L('xgon_wrap')))
    for at, old, name in ((BANK_AT, BANK_OLD, 'bank'), (DETUNE_AT, DETUNE_OLD, 'detune')):
        assert rd(at, 10) == old, (hex(at), rd(at, 10).hex())
        lit = ((at + 6) + 3) & ~3                                   # mov.l @(lit),r0 ; jmp @r0 ; nop ; [nop] ; lit
        code_ = (0xd000 | ((lit - ((at + 4) & ~3)) // 4)).to_bytes(2, 'big') + bytes.fromhex('402b0009')
        code_ += b'\x00\x09' * ((lit - at - len(code_)) // 2)
        out.append((at - BASE, code_ + L(name)))
    for pp, old in DRUM_SKIPS.items():
        at = DRUM_TABLE + 4 * pp
        assert rd(at, 4) == old.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, L('d%02x' % pp)))
    for at, old in DRUM_CHAIN.items():
        assert rd(at, 4) == old.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, L('d01' if old == 0x21eeae else 'd0b')))
    return out


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--size':
        code, labels = build()
        print(len(code), 'bytes;', {k: hex(v) for k, v in labels.items()})
    else:
        print('\n'.join(script_lines()))
