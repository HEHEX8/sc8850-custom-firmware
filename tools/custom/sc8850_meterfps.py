#!/usr/bin/env python3
"""Level meters at 40 updates a second instead of 20 (play screen and ALL screen).

MAIN's cyclic timer (the internal-ROM RTOS: event flag object 0xfffff220 doubles as a timer node, period at +6) is set
to 50 ms through 0x2ed0 (MAIN init, literal 0x2748cc; restored after a short wait in 0x27495e, literal 0x274990). Every
tick, MAIN calls 0x295238 (literal 0x2748dc), which sends message 11 to the current screen (0x295aa8, screen id
*(0x105fe72), gated by bit 0x80 of *(0x10602b6)). Screens count time in message-11 steps: the play screen subtracts 50 ms
per message from its pop-up timers (0x293752(50)), so message 11 itself must stay at 20 Hz.

The modification:
  - 0x2ed0 called with 50 from those two places gets 25 (other periods, e.g. the 100 ms wait, pass unchanged);
  - the tick handler goes through a stub that sends the real tick (0x295238) only when 45 ms or more have passed since
    the last real one on the internal ROM's millisecond counter *(0xfffff004) (state: the last real tick's ms, word at
    0x105ee94, a DEBUG MAIN counter only the power-on set-up writes and only that hidden screen reads; set to the time of
    each real tick, so a stalled MAIN loses ticks exactly as before and pop-ups keep their stock duration); on the other ticks it only redraws the meters: play screen (id 0x0d) or ALL
    screen (id 0x0e), when no system pop-up is counting down (bit 0x1000 of 0x10602b4, which makes 0x295238 skip
    message 11 too; Builds 0007 / 0008 lacked this check and drew meters over pop-ups) and 0x2938cc says no screen
    pop-up is up, calls the screen's meter routine (0x293cd2 through the
    play-screen literal 0x28cc1c, so the mode display hook stays in front of it; 0x287e24 for the ALL screen);
  - the peak marks count in refreshes (hold 10, then down 8 per refresh): hold 20 and down 4 keep their timing.

    local/venv/bin/python tools/custom/sc8850_meterfps.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
PERIOD_STUB = 0x2b6400
TICK_STUB = 0x2b6440
SET_PERIOD = 0x2ed0
PERIOD_LITERALS = (0x2748cc, 0x274990)
TICK_LITERAL, ROM_TICK = 0x2748dc, 0x295238
PLAY_METER_LITERAL, ROM_PLAY_METER = 0x28cc1c, 0x293cd2
ALL_METER = 0x287e24
NO_POPUP = 0x2938cc
SCREEN_ID, TICK_GATE = 0x105fe72, 0x10602b6
POPUP_FLAGS = 0x10602b4           # bit 0x1000: a system pop-up (0x2950aa) is counting down; 0x295238 then skips message 11
PLAY_ID, ALL_ID = 0x0d, 0x0e
MS = 0xfffff004
STATE = 0x105ee94
HALF = 25
PEAKS = [(0x293d4c, 0xe30a, 0xe314), (0x293d7a, 0x73f8, 0x73fc),     # play screen: hold 10 -> 20, down 8 -> 4
         (0x287e8e, 0xe30a, 0xe314), (0x287ebc, 0x73f8, 0x73fc)]     # ALL screen


def period_stub():
    a = Asm(PERIOD_STUB)
    a.w += [0x6043, 0x8832]                 # mov r4,r0 ; cmp/eq #50,r0
    a.br(0x8b, 'go')                        # bf go
    a.w += [0xe400 | HALF]                  # mov #25,r4
    a.label('go')
    a.lit(1, SET_PERIOD)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop
    return a.finish()


def tick_stub(play_meter):
    a = Asm(TICK_STUB)
    a.w += [0x4f22]                         # sts.l pr,@-r15
    a.lit(1, MS)
    a.w += [0x6112]                         # mov.l @r1,r1            ms
    a.lit(2, STATE)
    a.w += [0x6321, 0x633d,                 # mov.w @r2,r3 ; extu.w r3,r3   last real tick
            0x6013, 0x3038, 0x600d,         # mov r1,r0 ; sub r3,r0 ; extu.w r0,r0
            0xe42d, 0x3042]                 # mov #45,r4 ; cmp/hs r4,r0
    a.br(0x8b, 'half')                      # bf half
    a.w += [0x2211, 0x4f26]                 # mov.w r1,@r2 ; lds.l @r15+,pr   (now, not last + 50: a stalled MAIN
                                            #  loses ticks as the stock firmware does, so pop-up times stay the same)
    a.lit(0, ROM_TICK)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop               the real tick
    a.label('half')
    a.lit(1, TICK_GATE)
    a.w += [0x6011, 0xc880]                 # mov.w @r1,r0 ; tst #0x80,r0
    a.br(0x89, 'out')                       # bt out
    a.lit(1, POPUP_FLAGS)
    a.w += [0x6011, 0x4019, 0xc810]         # mov.w @r1,r0 ; shlr8 r0 ; tst #0x10,r0   (bit 0x1000: a pop-up is up)
    a.br(0x8b, 'out')                       # bf out: the real tick sends nothing to the screen either
    a.lit(1, SCREEN_ID)
    a.w += [0x6011, 0x8800 | PLAY_ID]       # mov.w @r1,r0 ; cmp/eq #0x0d,r0
    a.br(0x89, 'play')                      # bt play
    a.w += [0x8800 | ALL_ID]                # cmp/eq #0x0e,r0
    a.br(0x8b, 'out')                       # bf out
    a.lit(1, NO_POPUP)
    a.w += [0x410b, 0x0009, 0x2008]         # jsr @r1 ; nop ; tst r0,r0
    a.br(0x89, 'out')                       # bt out
    a.lit(1, ALL_METER)
    a.w += [0x410b, 0x0009]                 # jsr @r1 ; nop
    a.br(0xa0, 'out')                       # bra out
    a.w += [0x0009]
    a.label('play')
    a.lit(1, NO_POPUP)
    a.w += [0x410b, 0x0009, 0x2008]         # jsr @r1 ; nop ; tst r0,r0
    a.br(0x89, 'out')                       # bt out
    a.lit(1, play_meter)
    a.w += [0x410b, 0x0009]                 # jsr @r1 ; nop
    a.label('out')
    a.w += [0x4f26, 0x000b, 0x0009]         # lds.l @r15+,pr ; rts ; nop
    return a.finish()


def image_patches(img=None):
    """img: the program image the patches go onto (the play-screen meter literal may already point at a hook)."""
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd32 = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
    rd16 = lambda a: int.from_bytes(img[a - BASE:a - BASE + 2], 'big')
    play_meter = rd32(PLAY_METER_LITERAL)
    assert play_meter == ROM_PLAY_METER or 0x2b4000 <= play_meter < 0x2e0000, hex(play_meter)
    assert rd32(TICK_LITERAL) == ROM_TICK and all(rd32(x) == SET_PERIOD for x in PERIOD_LITERALS)
    ps, ts = period_stub(), tick_stub(play_meter)
    assert PERIOD_STUB + len(ps) <= TICK_STUB and TICK_STUB + len(ts) <= TICK_STUB + 0xc0
    out = [(PERIOD_STUB - BASE, ps), (TICK_STUB - BASE, ts), (TICK_LITERAL - BASE, TICK_STUB.to_bytes(4, 'big'))]
    out += [(x - BASE, PERIOD_STUB.to_bytes(4, 'big')) for x in PERIOD_LITERALS]
    for at, old, new in PEAKS:
        assert rd16(at) == old, hex(at)
        out.append((at - BASE, new.to_bytes(2, 'big')))
    return out


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
