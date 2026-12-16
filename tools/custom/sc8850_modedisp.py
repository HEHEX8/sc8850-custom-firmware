#!/usr/bin/env python3
"""Show the current system mode (GS / GM1 / GM2 / XG) on the SC-8850's play screen.

The firmware keeps no GS / GM1 / GM2 mode variable; it only re-initialises the parts. Two facts give the mode:
  - XG: the flag word RAM 0x1052ca0 (1 in the hidden XG mode; set by XG System On, cleared by any Roland SysEx)
  - otherwise part 1's byte +0x429 (part structures at *(0x1052850), 0x450 each), written only by the system
    resets: 0x48 by GS reset / power-on (0x205f02), 0 by GM1 System On (0x21cdc2), 0x7f by GM2 System On
    (0x21ceb6); no parameter SysEx, controller or panel edit touches it (coverage jobs + demo songs).

The text is written only when the play screen is drawn, not on its 20 Hz refresh: the screen handler 0x28cb00
draws everything on message 1 (calling 0x293540 through the literal 0x28cbc0) and redraws on message 3, whose
last step 0x28cdac first clears the screen (0x2730d8) and then draws the F-key tabs, ending with 0x294110
(literal 0x28cee8); both literals go to stubs that call the original and then draw the mode. A mode change
alone does not redraw the screen, so the 20 Hz refresh (0x293cd2 through 0x28cc1c) also calls the mode routine,
which then only compares the mode with the last one drawn (one RAM byte) and draws on a change.
The mode routine writes three characters with the firmware's small-font routine 0x273c74 (column, dot row,
char) at the top left, between the part / bank line and the instrument icon: a band found blank in every
play-screen state (level meters of all 16 parts, peak marks, 43 instruments' icons and names, drum part,
part A-D, mute / solo).

    local/venv/bin/python tools/custom/sc8850_modedisp.py > patch.txt     (xptrace progpatch lines)
"""
BASE = 0x200000
STUB_DRAW_ALL = 0x2b5100        # message 1 (draw the play screen)
STUB_REDRAW = 0x2b5140          # message 3 (redraw), after the tab drawing 0x28cdac
STUB_REFRESH = 0x2b5180         # message 11 (20 Hz refresh): draw only when the mode changed
MODE_ROUTINE = 0x2b5200
ROUTINE_TARGET = None           # 踏み台が呼ぶ先。None なら MODE_ROUTINE (第 117 回: mapcap の modedraw が、上限のとき反転して描く)
STRINGS = 0x2b52c0
HOOKS = [(0x28cbc0, 0x293540, STUB_DRAW_ALL, 1), (0x28cee8, 0x294110, STUB_REDRAW, 1),   # (literal, original, stub, force)
         (0x28cc1c, 0x293cd2, STUB_REFRESH, 0)]
STATE = 0x105ee9c               # last mode drawn (low byte of its string address); DEBUG MAIN's "Try Count", written
                                # only by the power-on RAM clear and read only by that hidden screen (0x2986dc)
DRAW_CHAR = 0x273c74            # small font (5 x 6), one character into the frame buffer 0x10549f0 (27 B per dot row)
LCD_DIRTY = 0x105eeec           # set to 1 by the drawing routines (0x273b48) when the LCD needs an update
XG_FLAG = 0x1052ca0
PART_BASE_PTR, MODE_BYTE = 0x1052850, 0x429
TEXT = ['GS ', 'GM1', 'GM2', 'XG ']
X0, Y0 = 0, 11                  # column 0 (x 0-17), dot rows 11-17: blank on every play-screen state


class Asm:
    def __init__(self, org):
        self.org, self.w, self.lits, self.fix, self.labels = org, [], [], [], {}

    def lit(self, reg, v):
        self.lits.append((len(self.w), v))
        self.w.append(0xd000 | (reg << 8))

    def br(self, op, label):
        self.fix.append((len(self.w), op, label))
        self.w.append(0)

    def label(self, name):
        self.labels[name] = len(self.w)

    def finish(self):
        for at, op, lab in self.fix:
            d = self.labels[lab] - (at + 2)
            assert -128 <= d < 128
            self.w[at] = (op << 8) | (d & 0xff)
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


def hook_stub(org, original, force):
    """Call the original (arguments in R4-R7 untouched), then the mode routine (R4 = force); return the
    original's R0."""
    a = Asm(org)
    a.w += [0x4f22, 0x2fe6]                 # sts.l pr,@-r15 ; push r14
    a.lit(1, original)
    a.w += [0x410b, 0x0009, 0x6e03]         # jsr @r1 ; nop ; mov r0,r14
    a.lit(1, ROUTINE_TARGET or MODE_ROUTINE)
    a.w += [0x410b, 0xe400 | force, 0x60e3]  # jsr @r1 ; mov #force,r4 ; mov r14,r0
    a.w += [0x6ef6, 0x4f26, 0x000b, 0x0009]  # pop r14 ; lds.l @r15+,pr ; rts ; nop
    return a.finish()


def mode_routine(x0=X0, y0=Y0):
    a = Asm(MODE_ROUTINE)
    a.w += [0x4f22, 0x2fe6, 0x2fd6]         # sts.l pr,@-r15 ; push r14, r13
    a.lit(0, XG_FLAG)
    a.w += [0x6001, 0x2008]                 # mov.w @r0,r0 ; tst r0,r0
    a.lit(14, STRINGS + 12)                 # "XG "
    a.br(0x8b, 'draw')                      # bf draw
    a.lit(0, PART_BASE_PTR)
    a.w += [0x6002]                         # mov.l @r0,r0
    a.lit(1, MODE_BYTE)
    a.w += [0x001c, 0x600c]                 # mov.b @(r0,r1),r0 ; extu.b r0,r0
    a.lit(14, STRINGS + 4)                  # "GM1"
    a.w += [0x8800]                         # cmp/eq #0,r0
    a.br(0x89, 'draw')
    a.lit(14, STRINGS + 8)                  # "GM2"
    a.w += [0x887f]                         # cmp/eq #127,r0
    a.br(0x89, 'draw')
    a.lit(14, STRINGS)                      # "GS "
    a.label('draw')
    # unless forced (R4 != 0), draw only when the mode differs from the last one drawn
    a.lit(1, STATE)
    a.w += [0x60e3, 0x600c, 0x2448]         # mov r14,r0 ; extu.b r0,r0 ; tst r4,r4
    a.br(0x8b, 'paint')                     # bf paint (forced)
    a.w += [0x6210, 0x622c, 0x3020]         # mov.b @r1,r2 ; extu.b r2,r2 ; cmp/eq r2,r0
    a.br(0x89, 'out')                       # bt out (unchanged)
    a.label('paint')
    a.w += [0x2100]                         # mov.b r0,@r1 (remember)
    a.w += [0xe000 | (13 << 8) | (x0 & 0xff)]   # mov #col0,r13
    for _ in range(3):
        a.w += [0x64d3, 0xe500 | (y0 & 0xff), 0x66e4]   # mov r13,r4 ; mov #y0,r5 ; mov.b @r14+,r6
        a.lit(0, DRAW_CHAR)
        a.w += [0x400b, 0x7d01]             # jsr @r0 ; add #1,r13
    a.lit(1, LCD_DIRTY)
    a.w += [0xe001, 0x2101]                 # mov #1,r0 ; mov.w r0,@r1
    a.label('out')
    a.w += [0x6df6, 0x6ef6, 0x4f26, 0x000b, 0x0009]   # pop r13, r14 ; lds.l @r15+,pr ; rts ; nop
    return a.finish()


def image_patches():
    out = []
    for lit, orig, stub, force in HOOKS:
        code = hook_stub(stub, orig, force)
        assert len(code) <= 0x40
        out.append((stub - BASE, code))
        out.append((lit - BASE, stub.to_bytes(4, 'big')))
    code = mode_routine()
    assert MODE_ROUTINE + len(code) <= STRINGS
    out.append((MODE_ROUTINE - BASE, code))
    out.append((STRINGS - BASE, b''.join(t.encode() + b'\0' for t in TEXT)))
    return out


def script_lines():
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches()]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
