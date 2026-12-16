#!/usr/bin/env python3
"""Fixes for confirmed SC-8850 firmware bugs (docs/不具合候補.md).

#10  XG drum voice select (0x2085de): with bank MSB 126 (XG SFX kits) the program number gets +120 with no upper bound,
     so programs 8 and up index past the SFX row of the kit table (data ROM 0x10a54e) into the GM2 row: the part plays
     a GM2 drum set and keeps a program byte of 128 or more, which the display's range check reports as the internal
     error "Parameter ID='00195' Is Over Range" (confirmed on the hardware). Fix: programs above 7 are taken as 7, whose
     entry is 0xff (no kit) like programs 2-7, so the existing code ignores the program change (restores the previous
     bank, program and map). The in-place code has no room: 0x2085ec-0x2085f4 build the stub address from a free
     16-bit pool word (0x208662, padding no instruction reads) and jump to the stub (the jump's delay slot is the next
     path's harmless "mov #120,r3").
#4   EFX Cutoff value "3.15Hz" between 2.5kHz and 4kHz (string 0x2850cc, used by Stereo Flanger, Stereo Chorus, Lo-Fi 2):
     " 3.15Hz" -> "3.15kHz" (same 8 bytes).
#17  Writing Use For Rhythm Part = OFF (40 1x 15 00) resets the part's Assign Mode (40 1x 14) to 1 even when the value does
     not change (0x215346-0x21535c: and #0xfd, or #1 on +0x3a1), so a bulk dump sent back (14 then 15 in address order)
     never restores Assign Mode. Fix: those two operations leave the bits alone (and #0xff, or #0). The drum branch
     (values 1, 2) still takes the settings of another part with the same drum map (0x206770), as before.
#19  (not applied) Stereo-EQ M1 / M2 frequency coefficient (0x22c728) truncated, so 315 Hz plays at 279 Hz. Rounding the
     byte alone (PEQ_ROUNDED) only moves it to 298.5 Hz in the emulator: the frequency x Q and gain records' other
     coefficients were made for the truncated F, so a real fix regenerates those records too (after the hardware test).
#20  Changing the GS Delay time (40 01 52-54, a Delay macro with another time) runs the delay-line rebuild (state table
     0x22202c); its step 3 (0x25c764) writes 0 to XP chip 0 CRAM 0x97, the Chorus feedback coefficient, and the restore
     steps never write it back, so Chorus Feedback stays off (not yet confirmed on the hardware). Fix: the last state of
     the rebuild (6, 0x25c9a0, which restores the delay levels and returns to 0) enters a stub that rewrites CRAM 0x97 from
     the Chorus settings (byte +2 of the block at *0x1053424, << 6, as the Chorus Feedback handler 0x25c35e does) and then
     runs the stock state 6. The mute during the rebuild stays.
#26  CHANNEL MSG RX PORT (00 01 bb, block bb) rewrites the part's Rx channel byte as (old & 0x0F) + port x 16
     (0x20ed5a-0x20ed66), which turns a part whose Rx channel is OFF (byte 0x40) back on at channel 1 of the port, even
     when the port does not change (not yet confirmed on the hardware). Fix, in place (same 7 instructions): the address
     is formed in R1 (dead afterwards) and an OFF byte is stored back unchanged:
       add r2,r1 ; mov.b @r1,r0 ; cmp/eq #64,r0 ; bt store ; and #15,r0 ; add r13,r0 ; store: mov.b r0,@r1
#25  FB P.Shifter (EFX 01 61): its LSP program image carries the Hi Gain shelf's b1 as +0x088d where the stored default
     Hi Gain (58, -6 dB) gives -0x083c (0xf7c4, table 0x228f1a); b0 and the pole match. Selecting the type leaves the image
     word, and resending 58 is skipped as unchanged, so the effect plays +1.8 dB lows / -7.8 dB highs instead of 0 / -6 dB
     until Hi Gain is changed (not yet confirmed on the hardware). Fix: the image's cc bytes 08 / 8d -> f7 / c4 in both
     channels, wherever the program sits (the DC-fix build keeps a relocated copy).

#31  XG SysEx (round 66): the XG parser is a byte-at-a-time state machine (0x21d608) whose handlers return the handler
     for the next byte. To skip unimplemented addresses it writes a resume address / handler to 0x1052cae / 0x1052cb8 and
     returns the ROLAND address stepper 0x20da4c, which reads the GS parser's variables (0x1052af8 / 0x1052b08 / 0x1052b0c)
     instead: the XG resume variables are never read. So (a) everything after an unimplemented byte in an XG multi-byte
     write is dropped (multi-part bulk: all of 0x12 Chorus Send onwards; effect bulk: Chorus Type and the returns), and
     (b) each dropped byte advances the GS 16-bit address 0x1052af8 (also every byte of a message to an unimplemented
     address high byte: 01 Information, 03-07 Insertion Effects, 10+ A/D), and when it wraps to 0x0000 (about 32,700
     such bytes after XG System On) it equals the GS resume 0x1052b08 (0) and the parser jumps to the GS handler
     0x1052b0c (0): PC = 0, exception loop, the module is dead. Fix: an XG stepper in free flash (compares 0x1052caa with
     0x1052cae, 7-bit carry, tail-calls 0x1052cb8 at the resume address) replaces 0x20da4c in the XG pool words; the
     address-high table entries that pointed at 0x20da4c (gaps) now ignore the message (0x20d9f6); the two direct-entry
     skips (0x21dd1a Dry Level / Variation Send, 0x21dbd8 lo 29-2f) formed the resume address as part << 4 | lo instead
     of part << 8 | lo (shll2 x 2 -> shll8); Portamento Time's exit, which returned the stepper without a resume, enters
     the stepper through an entry that first invalidates the resume (0xffff).
#32  XG Drum Setup (3n rr pp): the check that should ignore parameters pp >= 0x10 (0x21dd48-0x21dd66) computes
     (unsigned short)(addr << 16 | addr >> 16) = 0, so it never fires and pp indexes the 16-entry handler table with
     pp & 0xF: EQ Bass Gain (20) edits Pitch Coarse, EQ Treble Gain (21) Pitch Fine, EQ Bass Freq (24) Pan, EQ Treble
     Freq (25) Reverb Send, HPF Cutoff (50) and Velocity Sense Pitch (60) Pitch Coarse, Velocity Sense LPF (61) Pitch
     Fine. The setup number n (addr high & 0xF) is not checked either: setups 8-15 (38-3F) address past the 8 drum
     setups (0x104d79c + n x 0x50c) into the task stacks / ring buffer / voice buffers. Fix: the check computes the
     intended byte swap (lo << 8 | note > 0x0f80 <=> pp >= 0x10), and the setup pointer call goes through a stub that
     hands n >= 8 an unused RAM block (0x1010000) instead.
#33  XG Part Mode (08 nn 07): DRUMS1 (2) takes drum setup index 1, DRUMS2 (3) index 2, DRUMS3 / 4 (4 / 5) 3 / 4, while
     the Drum Setup SysEx 30 / 31 / 32 / 33 edits index 0 / 1 / 2 / 3 (and the default part 10 is index 0), so a part
     set to DRUMS1 ignores every Drum Setup 1 edit and follows Drum Setup 2 instead (off by one; confirmed by voice
     pitch in the emulator). Fix: the four immediates 'or #1..#4' -> 'or #0..#3' (DRUM (1) and DRUMS1 both index 0).

    local/venv/bin/python tools/custom/sc8850_bugfix.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
XG_STUB = 0x2b6520
XG_HOOK, XG_POOL_WORD, XG_CONTINUE = 0x2085ec, 0x208662, 0x208604
OFF_PC = 0x39d
STR_315 = 0x2850cc
ASSIGN_AND, ASSIGN_OR = 0x21534c, 0x21535a
PEQ_FREQ = 0x22c728                 # 16 x (byte, flag)
PEQ_ROUNDED = {2: (7, 8), 4: (12, 13), 5: (15, 16), 10: (49, 50), 12: (77, 78), 13: (97, 98), 14: (120, 121)}
CHO_STUB = 0x2b7a00
RXPORT_AT = 0x20ed5a
RXPORT_OLD = bytes.fromhex('6313 6023 332c 001c c90f 30dc 2300'.replace(' ', ''))
RXPORT_NEW = bytes.fromhex('312c 6010 8840 8901 c90f 30dc 2100'.replace(' ', ''))
PSHIFT_HI = [(bytes.fromhex('0020620800c0508d'), bytes.fromhex('002062f700c050c4')),
             (bytes.fromhex('0020660800c0508d'), bytes.fromhex('002066f700c050c4'))]
DLY_STATES, DLY_LAST, DLY_LAST_FN = 0x22202c, 6, 0x25c9a0      # the rebuild runs states 1..6, then 0
CHO_BLOCK, CRAM_WRITE, XP0, CRAM_CHO_FB = 0x1053424, 0x27252a, 0xa00000, 0x97

# XG (round 66): #31 stepper, #32 drum setup check, #33 part mode
XGSKIP_STUB = 0x2b7b00                                  # free flash (0x2b7a00 chorus-fb stub is < 0x40 B; bootdiag's measurement build reuses 0x2b7a00-)
XG_HI_TABLE, XG_HI_GAP, XG_IGNORE, GS_STEPPER = 0x201998, (1, 3, 5, 7), 0x20d9f6, 0x20da4c
XG_STEPPER_POOLS = (0x21ddb8, 0x21df14, 0x21e304, 0x21e424, 0x21ea60, 0x21ed40)
XG_STEPPER_POOL_NORESUME = 0x21ee60                    # Portamento Time exit
XG_SHIFTS = ((0x21dd1a, 0x21dd22), (0x21dbda, 0x21dbde))  # shll2 r12 x 2 -> shll8 r12 ; nop
XG_DRUM_CHECK_AT, XG_DRUM_CHECK_OLD = 0x21dd48, bytes.fromhex('d51d 2f40 64e1 644d 922b 2549 4529 634d 4328 253b'.replace(' ', ''))
XG_DRUM_CHECK_NEW = bytes.fromhex('0009 2f40 64e1 644d 922b 6543 4518 6343 4319 253b'.replace(' ', ''))
XG_DRUM_PTR_POOL, XG_DRUM_SETUP_FN, XG_DRUM_DUMMY = 0x21ddcc, 0x204622, 0x1010000   # pool word '01000560' (RAM pointer to 0x204622)
XG_PARTMODE = ((0x21e7b8, 0xcb01, 0xcb00), (0x21e712, 0xcb02, 0xcb01), (0x21e748, 0xcb03, 0xcb02), (0x21e77e, 0xcb04, 0xcb03))
XG_CAA, XG_CAE, XG_CB8 = 0x1052caa, 0x1052cae, 0x1052cb8


def xg_stepper_stubs():
    """Returns (code, noresume_entry, skip_entry, drum_entry, drum_ptr) laid out from XGSKIP_STUB."""
    a = Asm(XGSKIP_STUB)
    a.lit(1, XG_CAE)                        # noresume: cae = 0xffff, then skip
    a.w += [0xe0ff, 0x2101]                 # mov #-1,r0 ; mov.w r0,@r1
    a.label('skip')
    a.lit(1, XG_CAA)
    a.w += [0x6011, 0x600d]                 # mov.w @r1,r0 ; extu.w r0,r0          current address (mid << 8 | lo)
    a.lit(3, XG_CAE)
    a.w += [0x6231, 0x622d, 0x3020]         # mov.w @r3,r2 ; extu.w r2,r2 ; cmp/eq r2,r0
    a.br(0x8b, 'step')                      # bf step
    a.lit(3, XG_CB8)
    a.w += [0x6332, 0x432b, 0x0009]         # mov.l @r3,r3 ; jmp @r3 ; nop         resume handler takes this byte
    a.label('step')
    a.w += [0x6203, 0xc97f, 0x887f]         # mov r0,r2 ; and #0x7f,r0 ; cmp/eq #0x7f,r0
    a.br(0x8b, 'inc1')                      # bf inc1
    a.w += [0x727f, 0x7201]                 # add #0x7f,r2 ; add #1,r2             lo 7f -> next mid (+0x81 in all)
    a.label('inc1')
    a.w += [0x7201, 0x2121]                 # add #1,r2 ; mov.w r2,@r1
    skip_entry = XGSKIP_STUB + 2 * a.labels['skip']
    a.lit(0, skip_entry)
    a.w += [0x000b, 0x0009]                 # rts ; nop                            next byte: this stepper again
    a.label('drum')
    a.w += [0xe107, 0x3416]                 # mov #7,r1 ; cmp/hi r1,r4             setup number n > 7 ?
    a.br(0x89, 'dummy')                     # bt dummy
    a.lit(1, XG_DRUM_SETUP_FN)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop                        stock: setup base + n x 0x50c
    a.label('dummy')
    a.lit(0, XG_DRUM_DUMMY)
    a.w += [0x000b, 0x0009]                 # rts ; nop                            an unused RAM block takes the edit
    code = a.finish()
    drum_entry = XGSKIP_STUB + 2 * a.labels['drum']
    ptr = XGSKIP_STUB + len(code)           # 4-byte pointer word read in place of RAM 0x1000560
    return code + drum_entry.to_bytes(4, 'big'), XGSKIP_STUB, skip_entry, drum_entry, ptr


def xg_patches(img):
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    code, noresume, skip, drum, ptr = xg_stepper_stubs()
    assert all(b == 0xff for b in rd(XGSKIP_STUB, len(code))) and len(code) <= 0x80
    out = [(XGSKIP_STUB - BASE, code)]
    for i in XG_HI_GAP:
        at = XG_HI_TABLE + 12 * i + 8
        assert rd(at, 4) == GS_STEPPER.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, XG_IGNORE.to_bytes(4, 'big')))
    for at in XG_STEPPER_POOLS + (XG_STEPPER_POOL_NORESUME,):
        assert rd(at, 4) == GS_STEPPER.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, (noresume if at == XG_STEPPER_POOL_NORESUME else skip).to_bytes(4, 'big')))
    for a1, a2 in XG_SHIFTS:
        assert rd(a1, 2) == b'\x4c\x08' and rd(a2, 2) == b'\x4c\x08', (hex(a1), hex(a2))
        out += [(a1 - BASE, b'\x4c\x18'), (a2 - BASE, b'\x00\x09')]
    assert rd(XG_DRUM_CHECK_AT, len(XG_DRUM_CHECK_OLD)) == XG_DRUM_CHECK_OLD, rd(XG_DRUM_CHECK_AT, 20).hex()
    out.append((XG_DRUM_CHECK_AT - BASE, XG_DRUM_CHECK_NEW))
    assert rd(XG_DRUM_PTR_POOL, 4) == (0x1000560).to_bytes(4, 'big')
    out.append((XG_DRUM_PTR_POOL - BASE, ptr.to_bytes(4, 'big')))
    for at, old, new in XG_PARTMODE:
        assert rd(at, 2) == old.to_bytes(2, 'big'), hex(at)
        out.append((at - BASE, new.to_bytes(2, 'big')))
    return out


def xg_stub():
    a = Asm(XG_STUB)
    a.lit(0, OFF_PC)
    a.w += [0x024c, 0x622c,                 # mov.b @(r0,r4),r2 ; extu.b r2,r2       program
            0xe307, 0x3236]                 # mov #7,r3 ; cmp/hi r3,r2
    a.br(0x8b, 'ok')                        # bf ok
    a.w += [0x6233]                         # mov r3,r2                             above 7 -> 7 (no kit)
    a.label('ok')
    a.w += [0x7278, 0x0424]                 # add #120,r2 ; mov.b r2,@(r0,r4)
    a.lit(1, XG_CONTINUE)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop
    return a.finish()


def chorus_fb_stub():
    a = Asm(CHO_STUB)
    a.w += [0x4f22]                         # sts.l pr,@-r15
    a.lit(1, CHO_BLOCK)
    a.w += [0x6112, 0x8412, 0x650c,         # mov.l @r1,r1 ; mov.b @(2,r1),r0 ; extu.b r0,r5     Chorus Feedback
            0x4508, 0x4508, 0x4508]         # shll2 r5 x 3                                       << 6
    a.lit(4, CRAM_CHO_FB)
    a.lit(6, XP0)
    a.lit(1, CRAM_WRITE)
    a.w += [0x410b, 0x0009, 0x4f26]         # jsr @r1 ; nop ; lds.l @r15+,pr
    a.lit(1, DLY_LAST_FN)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop                                      stock state 6
    return a.finish()


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    assert rd(XG_HOOK, 10) == bytes.fromhex('9037024c7278a0070424'), rd(XG_HOOK, 10).hex()
    assert rd(XG_POOL_WORD, 2) == b'\xff\xff'
    assert rd(STR_315, 8) == b' 3.15Hz\x00'
    assert rd(ASSIGN_AND, 2) == b'\xc9\xfd' and rd(ASSIGN_OR, 2) == b'\xcb\x01'
    disp = (XG_POOL_WORD - (XG_HOOK + 4)) // 2
    assert 0 <= disp < 256 and XG_STUB >> 16 == 0x2b and (XG_STUB & 0xffff) < 0x8000
    hook = [0x9100 | disp,                  # mov.w @(pool),r1     (= stub & 0xffff)
            0xe32b, 0x4328, 0x313c,         # mov #0x2b,r3 ; shll16 r3 ; add r3,r1
            0x412b]                         # jmp @r1  (delay slot: the next path's mov #120,r3)
    stub = xg_stub()
    assert XG_STUB + len(stub) <= XG_STUB + 0x40
    for k, (old, new) in PEQ_ROUNDED.items():
        assert rd(PEQ_FREQ + 2 * k, 2) == bytes([old, 0]), (k, rd(PEQ_FREQ + 2 * k, 2).hex())
    assert rd(DLY_STATES + DLY_LAST * 4, 4) == DLY_LAST_FN.to_bytes(4, 'big')
    pshift = []
    for old, new in PSHIFT_HI:
        i = img.find(old)
        assert i >= 0, old.hex()
        while i >= 0:
            pshift.append((i, new))
            i = img.find(old, i + 1)
    assert rd(RXPORT_AT, len(RXPORT_OLD)) == RXPORT_OLD, rd(RXPORT_AT, 14).hex()
    cho = chorus_fb_stub()
    assert all(b == 0xff for b in rd(CHO_STUB, len(cho)))
    return [(XG_STUB - BASE, stub), (XG_POOL_WORD - BASE, (XG_STUB & 0xffff).to_bytes(2, 'big')),
            (XG_HOOK - BASE, b''.join(x.to_bytes(2, 'big') for x in hook)),
            (STR_315 - BASE, b'3.15kHz\x00'),
            (ASSIGN_AND - BASE, b'\xc9\xff'), (ASSIGN_OR - BASE, b'\xcb\x00')] + \
        [(CHO_STUB - BASE, cho), (DLY_STATES + DLY_LAST * 4 - BASE, CHO_STUB.to_bytes(4, 'big'))] + pshift + \
        [(RXPORT_AT - BASE, RXPORT_NEW)] + xg_patches(img)


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
