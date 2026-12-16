#!/usr/bin/env python3
"""Firmware bug fixes of round 70 (the hardware-confirmed EFX order bugs and drum-screen send, and the boot-time post to a queue that does not exist):
#22  Stereo Flanger (01 23): its update function 0x26d726 (r4 = mode, r5 = context, r6 = the new parameter record; type table
     entry 0x226fa4) rewrites the comb feedback coefficients (LSP words 0xe7 / 0x12a, with 0xe4 / 0x127, through 0x26dc0a from
     the feedback byte +5 clamped by 0x26f4f0) only when Pre Dly / Depth / Phase change, never when Feedback itself does, so
     Feedback alone keeps the old coefficient (the sound depends on the order the parameters were sent; hardware-confirmed
     2026-10-05). Fix: the table entry points to a stub that runs the stock function and then, for the update modes 2-4,
     0x26dc0a with the current feedback, as the Depth branch does.
#24  Bass Multi (04 05): the OD Amp branch of 0x25dbb0 mutes LSP words 0x165 and 0x130 while it rewrites the amp, but writes
     back only 0x130; 0x165 is the EQ Mid coefficient, so the EQ Mid boost / cut is lost until an EQ M parameter is sent again
     (hardware-confirmed 2026-10-05: the 2 kHz notch 5.1 dB shallower). Fix: the mute's word (pool 0x25e1fa, read only there)
     0x165 -> 0x130, so it mutes the amp word twice and leaves the EQ alone.

#28  The DRUM screen's [DEC]+[INC] send (0x289dba -> 0x290518, r4 = SubNum, r5 = parameter id) takes the parameter id from the
     screen's item table 0x278414 and the SubNum from pseudo parameter 910, which for the drum set number (parameter 195,
     TONE NUMBER, 40 1x 00) is not the drum part (the key / part A01): the module sends part A01's own tone
     instead of the drum part's set (hardware-confirmed 2026-10-07 on Build 0028: 40 11 00 = 00 00 while part 10 held 00 19).
     Changing the set with [INC] picks the part with 0x289fd2. Fix: the send's tail call (pool 0x289eb4 = 0x290518) goes
     through a stub that, for parameter 195, takes the part from 0x289fd2 as [INC] does.
#29  The panel's [DEC]+[INC] sends a value by building an RQ1 for the item's address (0x274324, buffer *(0x1054328)) and posting it to
     the module's own input; the RQ1 reply (DT1) is what goes out. EDIT ALL M.Tune (parameter 0x71, address 0C 10 00) and the 8
     U.INST items (0x146-0x14d, 40 4x 30-37) are addresses the RQ1 handler does not answer, so nothing goes out although the manual
     (p.136) lists both as sendable (hardware-confirmed 2026-10-07). Fix: the builder's call (pool 0x2730b8) goes through a stub:
     for M.Tune it turns the RQ1 into one for the GS Master Tune 40 00 00 (what the panel's M.Tune changes; the RQ1 handler
     answers it, and its reply goes out as for the other items); for U.INST it reads the value (getter 0x296d52, the SubNum
     recovered from the address's part nibble and port), builds the DT1 at the item's own address and posts it to the output
     queue 2 as the GS echo 0x21cb4c does.
#37  The system reverb's feedback loops on the hardware can settle into a limit cycle of a few LSB (values -4..+4 of the 24-bit
     output, -126 dBFS, wide-band, left / right uncorrelated) after a sound has passed through them: about 3 times in 4 after
     SC8850_XG_BRIDGE.mid or a Hisoutensoku cut, also on the stock firmware (2026-10-08). Inaudible, but the output never reaches
     digital silence (recording tools wait for it). Reverb Level 0 silences it at once; GS reset, All Sound Off, reverb time /
     character / macro changes do not clear the state (they re-excite it as often as they clear it), and the emulator does not
     reproduce it (its XP arithmetic at the LSB is not the hardware's). Fix: the 50 Hz effect task's call of the chorus tick
     0x25c240 (literal 0x26feb0, used only there) goes through a gate: after 12 s with every voice free (RAM 0x10004ac = 128)
     the reverb output level (XP chip 1 IRAM3 target 60, writer 0x2725ca) is set to 0, again every 64 ticks while idle; the
     first tick with a voice sounding writes the level back from the parameter (0x10542c9 x 4). Twelve seconds is longer than
     the longest reverb tail reaching the LSB (Reverb Time 127, RT60 6.6 s: -110 dB at 12 s); the parameters and the display
     stay as they are.
#35  The USB status task (0x2761fc) posts USB line events (0x81060000 / 0x81070000 / ...) to queue 5, the USB MIDI queue; with
     the rear switch at MIDI the firmware creates only queues 0-4 (count 0x1053344 = 5, 6 with USB), so at power-on the post
     0x25a846 takes the heap guard after the queue table (0xffffffff) as the buffer: a CPU address error at 0x25a87c, and
     after the handler skips the store it bumps the guard's 'index' and decrements two counters of the next block. No
     visible harm (the emulator boots on), but it corrupts the heap. Fix: the post's entry checks the queue number against
     the count and drops (returns 0, 'posted') a post to a queue that does not exist.

    local/venv/bin/python tools/custom/sc8850_bugfix2.py         (xptrace progpatch lines)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG = 0x2da000                                  # free program flash (after the XG extras 0x2d9000-)
FLANGER_ENTRY, FLANGER_FN, FB_COEF, CLAMP = 0x226fa4, 0x26d726, 0x26dc0a, 0x26f4f0
BMULTI_MUTE_POOL = 0x25e1fa
BUILD_POOL, BUILD_FN, GETVAL, PARSE, OUTBUF, MTUNE_ID, UINST_LO, UINST_HI = 0x2730b8, 0x274324, 0x296d52, 0x258b50, 0x1012d00, 0x71, 0x146, 0x14d
SETFLAG, FLAGOBJ, FLAGBIT = 0x2942, 0xfffff154, 0x4000
TICK_POOL, TICK_FN, FREE_VOICES, GATE_RAM, LEVEL_WRITE, XP1, REV_LEVEL_SLOT, REV_LEVEL_PARAM = 0x26feb0, 0x25c240, 0x10004ac, 0x1012d20, 0x2725ca, 0xa80000, 60, 0x10542c9
# #37's output gate (Build 0032-0034) is off from Build 0035: the root cause (chip 1's reverb input blocker stuck in
# its dead band) is fixed in the DSP program (tools/custom/sc8850_dcfix_patch.py xp1_input_nudge, round 78); the gate's
# code stays in flash, unused.
REVERB_GATE = False
IDLE_TICKS = 600                                # 12 s of the 50 Hz effect task
DRUMSEND_POOL, SEND_FN, DRUM_PART_FN, TONE_ID = 0x289eb4, 0x290518, 0x289fd2, 195
QPOST, QPOST_OLD, QPOST_CONT, QCOUNT, QTABLE = 0x25a846, bytes.fromhex('e368d11f4f120537051a'), 0x25a850, 0x1053344, 0x105334c

SRC = '''
flanger:    sts.l   pr,@-r15
            mov.l   r4,@-r15
            mov.l   r5,@-r15
            mov.l   r6,@-r15
            mov.l   #FLANGER_FN,r0
            jsr     @r0
            nop
            mov.l   @r15+,r6
            mov.l   @r15+,r5
            mov.l   @r15+,r4
            mov     r4,r0
            mov     #2,r1
            cmp/hs  r1,r0
            bf      fl_ret                  ; modes 0 / 1: nothing
            mov     #5,r1
            cmp/hs  r1,r0
            bt      fl_ret
            mov     #25,r0
            mov.b   @(r0,r5),r5             ; the offset the stock code adds
            mov.b   @(5,r6),r0              ; feedback
            mov     r0,r4
            mov     #0,r6
            mov     #127,r7
            mov.l   #CLAMP,r0
            jsr     @r0
            nop
            exts.b  r0,r4
            mov.l   #FB_COEF,r0
            jsr     @r0
            nop
fl_ret:     lds.l   @r15+,pr
            rts
            nop
            .pool
qpost:      mov.l   #QCOUNT,r1              ; #35: r5 = queue number, r4 = message
            mov.w   @r1,r0
            cmp/hs  r0,r5
            bt      qp_drop                 ; no such queue (queue 5 with the rear switch at MIDI)
            mov     #104,r3                 ; the stock entry (0x25a846-0x25a84f), then on at 0x25a850
            mov.l   #QTABLE,r1
            sts.l   macl,@-r15
            mul.l   r3,r5
            sts     macl,r5
            mov.l   #QPOST_CONT,r0
            jmp     @r0
            nop
qp_drop:    rts
            mov     #0,r0
            .pool
drumsend:   mov.w   #TONE_ID,r0             ; #28: r4 = SubNum (pseudo parameter 910), r5 = parameter id (item table); tail call
            cmp/eq  r5,r0
            bf      dsn_go
            sts.l   pr,@-r15
            mov.l   r5,@-r15
            mov.l   #DRUM_PART_FN,r0
            jsr     @r0                     ; the part the drum screen edits, as its [INC] uses
            nop
            mov     r0,r4
            mov.l   @r15+,r5
            lds.l   @r15+,pr
dsn_go:     mov.l   #SEND_FN,r0
            jmp     @r0
            nop
            .pool
; ===== #29: r4 = parameter id, r5 = the address's part nibble (0x280dec of the SubNum), r6 = the RQ1 buffer; returns the length =====
build:      sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov     r4,r8                   ; id
            mov     r5,r9                   ; part nibble
            mov     r6,r10                  ; the RQ1 buffer
            mov.l   #BUILD_FN,r0
            jsr     @r0
            nop
            mov     r0,r11                  ; length (returned at the end)
            mov.w   #MTUNE_ID,r0
            cmp/eq  r8,r0
            bf      bd_ui
            mov     #0x40,r0                ; M.Tune: ask for the GS Master Tune 40 00 00 (4 bytes) instead of 0C 10 00, which
            mov.b   r0,@(5,r10)             ; the RQ1 handler does not answer; the panel's M.Tune is that value
            mov     #0,r0
            mov.b   r0,@(6,r10)
            mov.b   r0,@(7,r10)
            mov     #5,r2
            mov     #0,r3
bd_m1:      mov     r2,r0
            mov.b   @(r0,r10),r0
            add     r0,r3
            add     #1,r2
            mov     r2,r0
            cmp/eq  #11,r0
            bf      bd_m1
            neg     r3,r3
            mov     #0x7f,r0
            and     r0,r3
            mov     #11,r0
            bra     bd_ret
            mov.b   r3,@(r0,r10)
bd_ui:      mov.w   #UINST_LO,r0
            cmp/ge  r0,r8
            bf      bd_ret
            mov.w   #UINST_HI,r0
            cmp/gt  r0,r8
            bt      bd_ret
            mov     r9,r0                   ; SubNum = port x 16 + the part of nibble x (0x280dec: 1-9 -> 0-8, 0 -> 9, 10-15 -> 10-15)
            tst     r0,r0
            bf      bd_u1
            bra     bd_u3
            mov     #9,r5
bd_u1:      mov     #10,r1
            cmp/hs  r1,r0
            bt      bd_u2
            add     #-1,r0
bd_u2:      mov     r0,r5
bd_u3:      mov.b   @(5,r10),r0             ; 40 / 50 / 60 / 70 -> port 0-3
            shlr2   r0
            shlr2   r0
            and     #3,r0
            shll2   r0
            shll2   r0
            add     r0,r5
            mov     r8,r4
            mov.l   #GETVAL,r0
            jsr     @r0                     ; the item's value
            nop
            mov.l   #OUTBUF,r1
            mov     r0,r7
            mov     #-16,r0                 ; F0 41 dev 42 12 + the item's address + value + sum F7
            mov.b   r0,@r1
            mov     #0x41,r0
            mov.b   r0,@(1,r1)
            mov.b   @(2,r10),r0
            mov.b   r0,@(2,r1)
            mov     #0x42,r0
            mov.b   r0,@(3,r1)
            mov     #0x12,r0
            mov.b   r0,@(4,r1)
            mov.b   @(5,r10),r0
            mov.b   r0,@(5,r1)
            mov     r0,r3
            mov.b   @(6,r10),r0
            mov.b   r0,@(6,r1)
            add     r0,r3
            mov.b   @(7,r10),r0
            mov.b   r0,@(7,r1)
            add     r0,r3
            mov     r7,r0
            and     #0x7f,r0
            mov.b   r0,@(8,r1)
            add     r0,r3
            neg     r3,r3
            mov     #0x7f,r0
            and     r0,r3
            mov     r3,r0
            mov.b   r0,@(9,r1)
            mov     #-9,r0
            mov.b   r0,@(10,r1)
            add     #-48,r15
            mov.l   #PARSE,r0
            mov     r1,r4
            mov     #11,r5
            mov     r15,r6
            jsr     @r0
            mov     #0,r7
            exts.w  r0,r8                   ; items
            mov     r15,r9
bd_post:    cmp/pl  r8
            bf      bd_flag
            mov.l   @r9+,r4
            mov     #2,r5                   ; the output queue (as the GS echo 0x21cb4c)
            mov.l   #QPOST_FN,r0
            jsr     @r0
            nop
            bra     bd_post
            add     #-1,r8
bd_flag:    add     #48,r15
            mov.l   #FLAGOBJ,r4
            mov.w   #FLAGBIT,r5
            mov.l   #SETFLAG,r0
            jsr     @r0
            nop
bd_ret:     mov     r11,r0
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ===== #37: the 50 Hz effect task's chorus tick, then the reverb output gate =====
revgate:    sts.l   pr,@-r15
            mov.l   #TICK_FN,r0
            jsr     @r0
            nop
            mov.l   #FREE_VOICES,r1
            mov.w   @r1,r0
            mov.w   #128,r2
            cmp/eq  r2,r0
            mov.l   #GATE_RAM,r1            ; +0 idle ticks (word), +2 muted (byte)
            bf      rg_busy
            mov.w   @r1,r0
            add     #1,r0
            extu.w  r0,r0
            mov.w   #IDLE_TICKS,r2
            cmp/eq  r2,r0
            bt      rg_mute
            mov.w   #IDLE_TICKS_RE,r2       ; every 64 ticks after: mute again (a level written meanwhile)
            cmp/eq  r2,r0
            bf      rg_store
            mov     r2,r0
            add     #-64,r0
            mov.w   r0,@r1
            bra     rg_ret
            nop
rg_store:   mov.w   r0,@r1
            bra     rg_ret
            nop
rg_mute:    mov.w   r0,@r1
            mov     #1,r0
            mov.b   r0,@(2,r1)
            mov     #REV_LEVEL_SLOT,r4
            mov     #0,r5
            mov.l   #XP1,r6
            mov.l   #LEVEL_WRITE,r0
            jsr     @r0
            nop
            bra     rg_ret
            nop
rg_busy:    mov     #0,r0
            mov.w   r0,@r1
            mov.b   @(2,r1),r0
            tst     r0,r0
            bt      rg_ret
            mov     #0,r0
            mov.b   r0,@(2,r1)
            mov.l   #REV_LEVEL_PARAM,r1     ; the reverb level back from the parameter
            mov.b   @r1,r5
            extu.b  r5,r5
            shll2   r5
            mov     #REV_LEVEL_SLOT,r4
            mov.l   #XP1,r6
            mov.l   #LEVEL_WRITE,r0
            jsr     @r0
            nop
rg_ret:     lds.l   @r15+,pr
            rts
            nop
            .pool
'''


def build():
    src = SRC
    for k, v in dict(FLANGER_FN=FLANGER_FN, CLAMP=CLAMP, FB_COEF=FB_COEF, QCOUNT=QCOUNT, QTABLE=QTABLE, QPOST_CONT=QPOST_CONT, TONE_ID=TONE_ID, DRUM_PART_FN=DRUM_PART_FN, SEND_FN=SEND_FN, BUILD_FN=BUILD_FN, GETVAL=GETVAL, PARSE=PARSE, OUTBUF=OUTBUF,
                         MTUNE_ID=MTUNE_ID, UINST_LO=UINST_LO, UINST_HI=UINST_HI, QPOST_FN=QPOST, FLAGOBJ=FLAGOBJ, FLAGBIT=FLAGBIT, SETFLAG=SETFLAG,
                         TICK_FN=TICK_FN, FREE_VOICES=FREE_VOICES, GATE_RAM=GATE_RAM, IDLE_TICKS_RE=IDLE_TICKS + 64, IDLE_TICKS=IDLE_TICKS,
                         REV_LEVEL_SLOT=REV_LEVEL_SLOT, XP1=XP1, LEVEL_WRITE=LEVEL_WRITE, REV_LEVEL_PARAM=REV_LEVEL_PARAM).items():
        src = src.replace('#' + k, '#%d' % v)
    return SA.assemble(ORG, src)


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, labels = build()
    assert all(b == 0xff for b in rd(ORG, len(code))), 'efxfix area not free'
    assert rd(FLANGER_ENTRY, 4) == FLANGER_FN.to_bytes(4, 'big')
    assert rd(BMULTI_MUTE_POOL, 2) == bytes.fromhex('0165')
    assert rd(QPOST, 10) == QPOST_OLD, rd(QPOST, 10).hex()
    assert rd(DRUMSEND_POOL, 4) == SEND_FN.to_bytes(4, 'big')
    assert rd(BUILD_POOL, 4) == BUILD_FN.to_bytes(4, 'big')
    assert rd(TICK_POOL, 4) == TICK_FN.to_bytes(4, 'big')
    # 0x25a846: mov.l @(0x25a84c),r0 ; jmp @r0 ; nop ; .long qpost   (mov.l pc-relative: not in a delay slot)
    return [(ORG - BASE, code), (FLANGER_ENTRY - BASE, labels['flanger'].to_bytes(4, 'big')),
            (BMULTI_MUTE_POOL - BASE, bytes.fromhex('0130')),
            (QPOST - BASE, bytes.fromhex('d001402b0009') + labels['qpost'].to_bytes(4, 'big')),
            (DRUMSEND_POOL - BASE, labels['drumsend'].to_bytes(4, 'big')),
            (BUILD_POOL - BASE, labels['build'].to_bytes(4, 'big')),
            ] + ([(TICK_POOL - BASE, labels['revgate'].to_bytes(4, 'big'))] if REVERB_GATE else [])


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
