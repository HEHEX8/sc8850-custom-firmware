#!/usr/bin/env python3
"""SERV speed-ups (bug candidate #15), all in free program flash at 0x2b4000:
  0x21f588 (256 slots per pass): the 68 B state copy (voice + 28 <-> 0x1004c7a) used the internal-ROM byte
           copy 0x840 (the work area is only 2-byte aligned); now long accesses with XTRCT (35 instead of 136
           DRAM accesses). Idle slots (state +2 = 0) are skipped without masking interrupts (a byte read needs
           no mask), the original head runs for the others.
  0x21f118 (each voice): the 248 B copy (voice + 12 <-> 0x1004b78) went to the internal-ROM long loop 0x820;
           now 64 + 64 + 64 + 56 B through the ROM's own unrolled copy (entries 0x796 / 0x79e of 0x780).
Register use matches the originals (R0 and R1 clobbered, R2 / R3 kept). The work-area addresses are
constants in the internal ROM (0xb7a8 returns 0x1004b78), so the copies themselves cannot be removed.

    local/venv/bin/python tools/custom/sc8850_fastcopy.py > patch.txt   (xptrace 'progpatch' lines)
"""
ORG = 0x2b4000            # free program flash (Build 0004 uses up to 0x2b1fff)
COPY68 = ORG
COPY248R = ORG + 0x140    # 248 B through the internal-ROM unrolled copy (0x796 = 64 B, 0x79e = 56 B entries of 0x780)
SLOT_STUB = ORG + 0x180
END = ORG + 0x1c0
# (the 248 B copy unrolled in program flash measured slower than the internal-ROM loop: 15.4 -> 16.9 % of the
# CPU on demo song 1, the flash fetches cost more than the loop; it now goes through the ROM's unrolled code.
# Running these from on-chip RAM is not possible: the SH7016 has 3 KB (0xfffff000-0xfffffbff), all of it
# used by the RTOS (TCBs and task stacks up to SERV's at 0xfffffbf4); 0xfffffc00- is reserved and faults.)
LITERALS = {0x21f650: COPY68, 0x21f2b0: COPY248R, 0x21f364: COPY248R}


def copy68_xtrct():
    """68 B between a 4-aligned and a 2-aligned buffer (either way round) with long accesses: aligned long
    loads, XTRCT (middle 32 bits of Rm:Rn) to shift by a half word, aligned long stores. 17-18 loads and
    17 stores instead of 68 + 68 byte accesses. Case dst = 2 mod 4 (copy in): S0..S16 = the source longs,
    dst gets hi(S0), then (lo(Sk) << 16 | hi(Sk+1)) for k = 0..15, then lo(S16). Case dst = 0 mod 4 (copy
    out): L0..L17 = the longs from src - 2 (reads 2 bytes either side, RAM only), dst k = lo(Lk) << 16 | hi(Lk+1)."""
    w, labels, fix = [], {}, []

    def xt(cur, nxt, k):        # load the next long, combine with the current one, store at 4k(r1)
        return [0x6026 | (nxt << 8),               # mov.l @r2+,r<nxt>
                0x6503 | (nxt << 4),               # mov r<nxt>,r5
                0x250d | (cur << 4),               # xtrct r<cur>,r5
                0x1150 | k]                        # mov.l r5,@(4k,r1)
    w += [0x2f26, 0x2f36, 0x2f46, 0x2f56]          # push r2, r3, r4, r5
    w += [0x6013, 0xc802]                          # mov r1,r0 ; tst #2,r0
    fix.append((len(w), 'B'))
    w.append(0x8900)                               # bt caseB (dst 4-aligned)
    # case A: dst = 2 mod 4, src 4-aligned
    w += [0x6326,                                  # mov.l @r2+,r3        S0
          0x6033, 0x4029,                          # mov r3,r0 ; shlr16 r0
          0x2101, 0x7102]                          # mov.w r0,@r1 ; add #2,r1
    cur, nxt = 3, 4
    for k in range(16):
        w += xt(cur, nxt, k)
        cur, nxt = nxt, cur
    w += [0x7140, 0x2101 | (cur << 4)]             # add #64,r1 ; mov.w r<S16>,@r1
    fix.append((len(w), 'X'))
    w += [0xa000, 0x0009]                          # bra exit ; nop
    labels['B'] = len(w)
    w += [0x72fe, 0x6326]                          # add #-2,r2 ; mov.l @r2+,r3   L0
    cur, nxt = 3, 4
    for k in range(17):
        if k == 16:
            w.append(0x7140)                       # add #64,r1
        w += xt(cur, nxt, k % 16)
        cur, nxt = nxt, cur
    labels['X'] = len(w)
    w += [0x65f6, 0x64f6, 0x63f6, 0x000b, 0x62f6]  # pop r5, r4, r3 ; rts ; pop r2
    for at, lab in fix:
        d = (labels[lab] - (at + 2))
        assert 0 <= d < 256
        w[at] |= d if w[at] & 0xf000 == 0x8000 else d & 0xfff
    return w


def copy248_rom():
    """248 B = 64 + 64 + 64 + 56 through the internal-ROM unrolled long copy of 0x780 (entered past its size
    dispatch; it ends with 'rts ; mov.l @r15+,r3', so r3 is pushed in each jsr's delay slot). Loads and
    stores as before but without the 0x820 loop's compare / branch per long, and the fetches stay in the
    internal ROM. Base 4-aligned; literals at the end."""
    w = [0x4f22, 0x2f36, 0x2f26]                    # sts.l pr,@-r15 ; push r3, r2
    lits = []

    def lit(v):
        lits.append((len(w), v))
        w.append(0xd300)                            # mov.l @(lit,pc),r3
    lit(0x796)
    for _ in range(3):
        w += [0x430b, 0x2f36, 0x7140, 0x7240]       # jsr @r3 ; push r3 (delay) ; add #64,r1 ; add #64,r2
    lit(0x79e)
    w += [0x430b, 0x2f36]                           # jsr @r3 ; push r3 (delay): 56 B
    w += [0x62f6, 0x63f6, 0x4f26, 0x000b, 0x0009]   # pop r2, r3 ; lds.l @r15+,pr ; rts ; nop
    if len(w) % 2:
        w.append(0x0009)
    pool = len(w)
    for k, (at, v) in enumerate(lits):
        slot = pool + 2 * k
        disp = (2 * slot - ((2 * at) & ~3) - 4) // 4
        assert 0 <= disp < 256
        w[at] |= disp
        w += [v >> 16, v & 0xffff]
    return w


def copy248_rom():
    """248 B = 64 + 64 + 64 + 56 through the internal-ROM unrolled long copy of 0x780 (entered past its size
    dispatch; it ends with 'rts ; mov.l @r15+,r3', so r3 is pushed in each jsr's delay slot). Loads and
    stores as before but without the 0x820 loop's compare / branch per long, and the fetches stay in the
    internal ROM. Base 4-aligned; literals at the end."""
    w = [0x4f22, 0x2f36, 0x2f26]                    # sts.l pr,@-r15 ; push r3, r2
    lits = []

    def lit(v):
        lits.append((len(w), v))
        w.append(0xd300)                            # mov.l @(lit,pc),r3
    lit(0x796)
    for _ in range(3):
        w += [0x430b, 0x2f36, 0x7140, 0x7240]       # jsr @r3 ; push r3 (delay) ; add #64,r1 ; add #64,r2
    lit(0x79e)
    w += [0x430b, 0x2f36]                           # jsr @r3 ; push r3 (delay): 56 B
    w += [0x62f6, 0x63f6, 0x4f26, 0x000b, 0x0009]   # pop r2, r3 ; lds.l @r15+,pr ; rts ; nop
    if len(w) % 2:
        w.append(0x0009)
    pool = len(w)
    for k, (at, v) in enumerate(lits):
        slot = pool + 2 * k
        disp = (2 * slot - ((2 * at) & ~3) - 4) // 4
        assert 0 <= disp < 256
        w[at] |= disp
        w += [v >> 16, v & 0xffff]
    return w


def copy68():
    w = [0x2f16, 0x2f26]                          # mov.l r1,@-r15 ; mov.l r2,@-r15
    left = 34                                     # words
    while left:
        n = min(16, left)
        for d in range(n):
            w += [0x6025, 0x8110 | d]             # mov.w @r2+,r0 ; mov.w r0,@(2d,r1)
        left -= n
        if left:
            w.append(0x7120)                      # add #32,r1
    return w + [0x62f6, 0x000b, 0x61f6]           # mov.l @r15+,r2 ; rts ; mov.l @r15+,r1


# The 248 B work area (0x1004b78 = voice + 12) as the internal-ROM voice code uses it (tools/firmware/sc8850_workarea.py over the
# coverage workloads and the 42 ROM songs, local/analysis/workarea.json): longs 0-33 and 56-60 are read, longs 0-5, 8-15,
# 18-26, 30-32, 36, 37, 40, 41, 44, 45, 48, 49, 52, 53, 56-59 are written; longs 34, 35, 38, 39, 42, 43, 46, 47, 50, 51,
# 54, 55, 61 are never touched (the second half of each 16 B record from 128 on). So the copy in needs the read longs and
# the copy out the written ones (the read-only longs copied back carry their own value: harmless, and keeps the runs long).
COPY248_IN = [(0, 64), (64, 64), (128, 8), (224, 20)]                   # (byte offset, length): longs 0-33, 56-60
COPY248_OUT = [(0, 64), (64, 64), (128, 4), (144, 8), (160, 8), (176, 8), (192, 8), (208, 8), (224, 16)]
COPY248_UNTOUCHED = [34, 35, 38, 39, 42, 43, 46, 47, 50, 51, 54, 55, 61]  # longs never copied in: canaries live there
WORK248 = 0x1004b78


def copy248_partial(org):
    """copy248_rom with only the longs the internal ROM reads copied in (r1 = the work area) and only the longs it
    writes copied out: 40 and 47 longs instead of 62 each way. Same contract (r0, r1 clobbered, r2, r3 kept)."""
    from sc8850_modedisp import Asm
    a = Asm(org)
    a.w += [0x4f22, 0x2f36, 0x2f26]                 # sts.l pr,@-r15 ; push r3, r2
    a.lit(0, WORK248)
    a.w += [0x3100]                                 # cmp/eq r0,r1
    a.br(0x8b, 'out')

    def segs(plan):
        at = 0
        for off, n in plan:
            d = off - at
            while d > 0:
                k = min(d, 127)
                a.w += [0x7100 | k, 0x7200 | k]     # add #k,r1 ; add #k,r2
                d -= k
            at = off
            a.lit(3, 0x796 + (64 - n) // 4 * 4)     # the ROM's unrolled entry for n bytes (0x796 = 64 B, 2 words a long)
            a.w += [0x430b, 0x2f36]                 # jsr @r3 ; push r3 (delay slot: the entry ends with rts ; pop r3)
        a.w += [0x62f6, 0x63f6, 0x4f26, 0x000b, 0x0009]   # pop r2, r3 ; lds.l @r15+,pr ; rts ; nop

    segs(COPY248_IN)
    a.label('out')
    segs(COPY248_OUT)
    return a.finish()


# 0x21f588 visits 256 slots per pass; for an idle slot (state byte +2 = 0) it masks interrupts, reads the
# byte and unmasks. A byte read needs no mask, so the loop head now reads it first and goes straight to the
# loop step (0x21f62a) when it is 0; otherwise a stub runs the original head (mask, re-read) and returns to
# 0x21f5b6 with r0 = state, as before. R3 is reloaded by every path after the head.
SLOT_HEAD = 0x21f5a4


def slot_head():
    """9 words in place of 0x21f5a4-0x21f5b5."""
    w = [0x84e2, 0x2008,                       # mov.b @(2,r14),r0 ; tst r0,r0
         0x8900 | ((0x21f62a - (SLOT_HEAD + 4 + 4)) // 2),   # bt 0x21f62a (at 0x21f5a8)
         0xd301, 0x432b, 0x0009,               # mov.l @(lit),r3 ; jmp @r3 ; nop
         SLOT_STUB >> 16, SLOT_STUB & 0xffff, 0x0009]        # literal at 0x21f5b0 (4-aligned) ; spare
    return w


def slot_stub():
    """The original head (0x21f5a4-0x21f5b5) from flash, then back to 0x21f5b6 (or 0x21f60e for state 0)."""
    w = [0x9300,                               # mov.w @(lit16),r3 = 0xff0f
         0x0002, 0x2039, 0xcb70, 0x400e,       # stc sr,r0 ; and r3,r0 ; or #0x70,r0 ; ldc r0,sr
         0x84e2, 0x600c, 0x8800,               # mov.b @(2,r14),r0 ; extu.b r0,r0 ; cmp/eq #0,r0
         0x8b00,                               # bf +n -> to_b6
         0xd300, 0x432b, 0x0009,               # mov.l @(lit 0x21f60e),r3 ; jmp @r3 ; nop
         0xd300, 0x432b, 0x0009]               # to_b6: mov.l @(lit 0x21f5b6),r3 ; jmp @r3 ; nop
    w[8] |= (12 - (8 + 2))                     # bf target index 12
    # literal pool (4-aligned): 0xff0f word, then the two longs
    while (len(w) * 2) % 4:
        w.append(0x0009)
    pool = len(w)
    w += [0xff0f, 0x0009, 0x0021, 0xf60e, 0x0021, 0xf5b6]
    w[0] |= (2 * pool - (0 + 4)) // 2          # mov.w disp (pc + 4 + 2d)
    for at, slot in ((9, pool + 2), (12, pool + 4)):
        w[at] |= (2 * slot - ((2 * at) & ~3) - 4) // 4
    return w


def image_patches():
    """[(program ROM offset, bytes)]"""
    out = []
    for at, words in ((COPY68, copy68_xtrct()), (COPY248R, copy248_rom()), (SLOT_STUB, slot_stub())):
        code = b''.join(x.to_bytes(2, 'big') for x in words)
        nxt = min([a for a in (COPY248R, SLOT_STUB, END) if a > at])
        assert at + len(code) <= nxt, hex(at)
        out.append((at - 0x200000, code))
    out.append((SLOT_HEAD - 0x200000, b''.join(x.to_bytes(2, 'big') for x in slot_head())))
    for lit, to in LITERALS.items():
        out.append((lit - 0x200000, to.to_bytes(4, 'big')))
    return out


def script_lines():
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches()]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
