#!/usr/bin/env python3
"""Part level meters and input stall counters out over USB (custom firmware, round 93; asked by 8850SEQ).

Commands: Roland DT1 to model 0x45 (display), address 30 cc 00, handed over by the USB flash handler's dispatch
(tools/custom/sc8850_usbflash.py, commands 14 / 15 jump to CMD). Replies and pushes go out as F0 41 10 45 12 30 7F cc
... sum F7 at USB Part A, the same way as that handler's replies.
  30 0E 00 [n [m]] METER: reply 30 7F 0E + the levels (0-127) of 16 parts per port in the mask m (bit 0 = A ... bit 3 = D;
                 0 or left out at power-on = all four: A01-A16, B01-B16, C01-C16, D01-D16). With n, also push the same
                 message every n ticks of MAIN's 25 ms meter timer (n = 2: 20 a second, 1: 40) when the levels differ from
                 the last push (nothing goes out while they stay the same, e.g. silence); n = 0 stops. m stays set.
  30 0F 00 [f]   COUNTS: reply 30 7F 0F usb(5 septets) din(5 septets). With f, f != 0 pushes the same message from the
                 next tick on whenever a count has changed (at most one a tick), f = 0 stops.
A part's level is what the play screen's meter shows (0x293cd2): the strength from 0x204e90 (the loudest of the part's
sounding voices: (voice +172 >> 2) * (voice +156 >> 2) >> 15, 32767 at most), >> 8, through the bar table 0x28056c
(128 entries, 0-127). The function is inlined (the part table looked up once, an idle part skipped without locking,
a chain walked with interrupts masked instead of the RTOS lock): a message took about 30,000 states through 64 calls of
0x204e90 (414 a silent part), inlined about 4,000 with a few parts sounding.
Pushes skip SCRX: with the rear switch at USB they go straight into queue 5's output ring with one flag to the USB task
(Build 0065, with tools/custom/sc8850_usbout.py sending them in one go): a 64-part message about 80,000 states instead of
153,000 through queue 2 (emulator, light load). One-shot replies take the USB flash handler's path (queue 2).
Counts (32 bits, from power-on):
  usb  5 ms waits of the USB input task: queue 5 (USB MIDI, 256 entries) full, the task stops taking bytes from the
       USB sub-MCU and retries every 5 ms (0x276440: the timer call 0x2ed0(5) through the literal 0x276338, counted when
       it returns to 0x276444). Nothing is lost there; count x 5 ms = time the input stood still.
  din  "MIDI Buff. Full" alerts (0x289554(2) through MAIN's literal 0x274988): a DIN input ring overflowed (SCI0 or
       SCI1; the stock firmware drops the ring and sends All Notes Off). Overflows that come together count once.
Code at ORG (free program flash; tools/custom/sc8850_ringclear.py's experiment uses 0x2d7000-), DRAM at MV (free in the
stock firmware and every module, below the USB flash handler's 0x1063c00-; the writer's stack only grows into it while
the flash is written, when nothing else runs). The variables start from zero when the magic word is missing.
The tick hook takes MAIN's tick literal 0x2748dc (sc8850_meterfps.py's stub) and jumps on to whatever it held.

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
CMD = ORG                                   # usbflash's dispatch jumps here (commands 14 and 15)
MV, MBUF, MLAST = 0x1063a80, 0x1063aa0, 0x1063b00   # variables, push message (96 B), the levels last pushed (64 B)
MAGIC = 0x4d54524f                          # 'MTRO'
TICK_LITERAL = 0x2748dc
WAIT_LITERAL, WAIT_FN, WAIT_RET = 0x276338, 0x2ed0, 0x276444
ALERT_LITERAL, ALERT_FN = 0x274988, 0x289554
LEVEL_FN, PART_TAB, BAR_TAB = 0x204e90, 0x28054c, 0x28056c
# 0x204e90's pieces: the part table's base from the function at *(0x1000598), 1104 B a part, its voice chain (+596:
# nodes, voice at +0, next node +16), a voice's two levels (+172, +156) and the next voice of the node (+260)
PARTS_FN, PART_SIZE, PART_CHAIN, V_A, V_B, V_NEXT, SAT = 0x1000598, 1104, 596, 172, 156, 260, 0x3fffffff
PARSE, QPOST, SETFLAG, FLAGOBJ, FLAGBIT = 0x258b50, 0x25a846, 0x2942, 0xfffff154, 0x4000
QCOUNT, QTABLE, USB0_TCB, USB0_BIT = 0x1053344, 0x105334c, 0xfffff088, 0x1000   # queue count (word), descriptor table, USB0 output flag

# MV: +0 magic, +4 usb waits, +8 din alerts, +12 push period (byte), +13 countdown, +14 count pushes on, +15 port mask,
#     +16 / +20 the counts last sent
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
; ---- from the USB flash handler (its frame: r4 = message, r10 = data, r11 = the checksum byte; ends in H_SEND)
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
            mov.l   #MLAST,r1           ; the next push goes out whatever it holds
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

; ---- the timer call of the USB input task's 5 ms retry (literal 0x276338: every 0x2ed0 call of that task)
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

; ---- MAIN's status pop-up call (literal 0x274988): code 2 = MIDI Buff. Full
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

; ---- MAIN's 25 ms meter tick (literal 0x2748dc), then on to the previous target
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

; ---- pushes from MAIN (r14 = MV), in MBUF
pmeter:     sts.l   pr,@-r15
            mov.l   #MBUF,r13
            bsr     hdr
            mov     #14,r5
            bsr     fill
            nop
            mov.l   #MBUF,r1            ; unchanged since the last push: nothing goes out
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

; ---- r13 = MBUF, r5 = command: F0 41 10 45 12 30 7F cc at r13, r13 advanced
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

; ---- the levels of the ports in the mask (MV +15) at r13 (advanced), r14 = MV; keeps r11-r14. 0x204e90 inlined: the part table base once, a part with no voice
;      chain is 0 at once, a chain is walked with interrupts masked (the stock function locks through the RTOS)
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
            mov     r0,r11              ; ports still to look at, bit 0 = this one
            mov     #0,r8
fl:         mov     r8,r0
            and     #15,r0
            tst     r0,r0
            bf      fl_in
            mov     r11,r0              ; a port's first part: skip the port when its bit is off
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
            shlr16  r9                  ; >> 15 (strength), >> 8 (bar table index)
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

; ---- the counts at r13 (r14 = MV), and taken as the last sent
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
; r0 = value, r1 = septets: written at r13 (high first), r13 advanced; uses r0-r3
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

; ---- r13 = the end of the message in MBUF: checksum, F7, then USB-MIDI SysEx packets (CIN 4, the last 5 / 6 / 7, cable 0)
;      built here. With the USB queue there (6 queues: rear switch USB) they go straight into queue 5's output ring, all of
;      them or none (best effort: a ring with less than 32 free entries drops the push), and USB0's flag 0x1000 is set
;      once, so the USB task sends them in one go (tools/custom/sc8850_usbout.py); otherwise (rear switch MIDI) they go
;      to the output queue 2 as the stock senders' do. Interrupts are masked around each post. Keeps r14.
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
            mov     #0,r8               ; r8 = queue 5's descriptor, or 0: through queue 2
            mov.l   #QCOUNT,r1
            mov.w   @r1,r0
            cmp/eq  #6,r0
            bf      ms_go
            mov.l   #QTABLE,r1
            mov.l   @r1,r8
            mov.w   #520,r0             ; 5 x 104
            add     r0,r8
            mov.w   @(16,r8),r0         ; free = read - write - 1 (mod size)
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
            lds.l   @r15+,pr            ; no room: this push is dropped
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
; r4 = CIN, r11 = bytes (1-3) from r9 (advanced): the packet, into queue 5's output ring (r8) or queue 2; uses r10, r11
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
            mov.w   @(18,r8),r0         ; the output ring: buffer +12, write +18, size +20 (the USB task reads +16)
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
    """img: the image with every other modification applied (MAIN's tick literal already points at the meter-rate
    stub). Returns (offset, bytes) pairs; the tick literal's pair replaces the one already there.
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
