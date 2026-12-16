#!/usr/bin/env python3
"""Measures the XP effects DSP's arithmetic on the module (#37): a small test program replaces the program of XP chip 1
(0xa80000, the system reverb / chorus) through the custom firmware's poke command, makes each input with an immediate,
multiplies it by a coefficient and stores the result in an IRAM3 cell, which the peek command reads back the way the
stock firmware reads IRAM3 (long read of 0x3200 + 4n, then 0x3912 / 0x3910). The module is reset afterwards (the
reverb program comes back with the boot). The same messages run in the emulator for the model's answer.

    local/venv/bin/python tools/firmware/sc8850_xpprobe.py hw   [--keep]     (--keep: no reset at the end)
    local/venv/bin/python tools/firmware/sc8850_xpprobe.py emu IMAGE.bin [--round trunc|floor|near|nearup]

Needs Build 0034 with the peek / poke / reset commands (tools/custom/sc8850_usbflash.py, display SysEx 30 0A / 0B / 07).
Instruction words (tools/dsp/xp_dsp_dis.py): store 14-15 (1 load IRAM, 3 store accumulator), IRAM address 6-13
(0xc0 + n = IRAM3 cell n), op 0-5 (mode << 4 | function); function 13 mode 1 / 2 = acc & / | immediate (CRAM; inputs are made positive, then negated with function 6), function 1 = issue a multiply (mode 2: the IRAM read latch) by the CRAM coefficient (signed 14 bit << {0,1,2,4},
1.0 = 8192), function 5 = acc = the last product.
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402

CHIP = 0xa80000
PRAM, CRAM, IRAM3 = CHIP + 0x3400, CHIP + 0x2c00, CHIP + 0x3200
RB_HI, RB_LO = CHIP + 0x3912, CHIP + 0x3910
SLOTS = 288
PEEK, POKE, RESET = 10, 11, 7
IN_CELL, OUT_CELL = 0x10, 0x20        # IRAM3 cells: inputs from 0x10, results from 0x20 (state cells, below the parameters)

# (input, CRAM coefficient word): the products' fractions cover +-1/2, +-1/4, +-3/4 and the ties of both signs
CASES = [(1, 0x1000), (-1, 0x1000), (3, 0x1000), (-3, 0x1000), (1, 0x3000), (-1, 0x3000), (3, 0x3000), (-3, 0x3000),
         (5, 0x0800), (-5, 0x0800), (7, 0x0800), (-7, 0x0800), (1, 0x1800), (-1, 0x1800), (3, 0x2800), (-3, 0x2800),
         (4097, 0x1000), (-4097, 0x1000), (100, 0x0f80), (-100, 0x0f80), (100, 0x3700), (-100, 0x3700),
         (1, 0x1fff), (-1, 0x1fff), (2, 0x0001), (-2, 0x0001), (8191, 0x0001), (-8191, 0x0001)]


def sext(v, bits):
    v &= (1 << bits) - 1
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def coef(c):
    return sext(c & 0x3fff, 14) << [0, 1, 2, 4][c >> 14]


def word(store=0, mem=0, op=0):
    return (store << 14) | (mem << 6) | op


def program():
    """(PRAM words, CRAM words) of 288 slots."""
    pram, cram = [0] * SLOTS, [0] * SLOTS
    pc = 0
    for k, (v, c) in enumerate(CASES):
        steps = [(word(op=0x1d), 0x0000),                       # acc = acc & 0
                 (word(op=0x2d), abs(v) & 0x3fff)]               # acc = acc | |v| (a negative immediate would be
        if v < 0:                                                # 0x00ffffff-like and saturate in the 24-bit cell)
            steps.append((word(op=0x06), 0))                     # acc = -acc
        steps += [
                 (word(store=3, mem=0xc0 + IN_CELL + (k & 15)), 0),
                 (word(store=1, mem=0xc0 + IN_CELL + (k & 15)), 0),
                 (word(op=0x21), c),                             # multiply the IRAM read latch by c
                 (word(op=0x05), 0),                             # acc = product
                 (word(store=3, mem=0xc0 + OUT_CELL + k), 0)]    # cell <- acc (before this slot's ALU)
        for w, cr in steps:
            pram[pc], cram[pc] = w, cr
            pc += 1
    assert pc <= SLOTS and OUT_CELL + len(CASES) <= 0x3c
    return pram, cram


def poke_messages(entries, per=16):
    """entries: [(size, address, value)] -> SysEx messages of up to `per` writes."""
    out = []
    for i in range(0, len(entries), per):
        data = b''.join(bytes([s]) + H.sept(a, 5) + H.sept(v & 0xffffffff, 5) for s, a, v in entries[i:i + per])
        out.append(H.dt1(POKE, data))
    return out


def peek_message(reads):
    return H.dt1(PEEK, b''.join(bytes([s]) + H.sept(a, 5) for s, a in reads))


def readback_reads(cells):
    reads = []
    for n in cells:
        reads += [(4, IRAM3 + 4 * n), (2, RB_HI), (2, RB_LO)]
    return reads


def decode_readback(values):
    """peek reply values (long, hi, lo per cell) -> 24-bit signed cell values."""
    return [sext(((values[i + 1] & 0xff) << 16) | (values[i + 2] & 0xffff), 24) for i in range(0, len(values), 3)]


def peek_values(rep):
    """All peek replies' values, in order (one reply per peek message: keep the messages small, 4 cells each)."""
    out = []
    for cmd, p in rep:
        if cmd == PEEK:
            out += [H.unsept(p[5 * k:5 * k + 5]) for k in range(len(p) // 5)]
    return out or None


def expected(v, c):
    p = v * coef(c)
    q, r = divmod(abs(p), 8192)
    trunc = q if p >= 0 else -q
    floor = p >> 13
    near = (abs(p) + 4096) // 8192 * (1 if p >= 0 else -1)
    nearup = (p + 4096) >> 13
    return dict(trunc=trunc, floor=floor, near=near, nearup=nearup, exact=p / 8192)


def messages():
    pram, cram = program()
    pokes = [(2, CRAM + 2 * i, cram[i]) for i in range(SLOTS)] + [(4, PRAM + 4 * i, pram[i]) for i in range(SLOTS)]
    cells = list(range(OUT_CELL, OUT_CELL + len(CASES)))
    return poke_messages(pokes), [peek_message(readback_reads(cells[i:i + 4])) for i in range(0, len(cells), 4)]


def report(cells):
    rules = ['trunc', 'floor', 'near', 'nearup']
    hits = {r: 0 for r in rules}
    print(f'{"input":>7} {"coef":>6} {"exact":>10} {"got":>7}   ' + ' '.join(f'{r:>6}' for r in rules))
    for (v, c), got in zip(CASES, cells):
        e = expected(v, c)
        for r in rules:
            hits[r] += e[r] == got
        print(f'{v:7d} {c:06x} {e["exact"]:10.4f} {got:7d}   ' + ' '.join(f'{e[r]:6d}' for r in rules))
    print('matches:', ', '.join(f'{r} {hits[r]}/{len(CASES)}' for r in rules))


def run_hw(keep):
    pokes, peek = messages()
    H.talk(pokes, listen=0.3)
    vals = peek_values(H.talk(peek, listen=1.0))
    if not keep:
        H.talk([H.dt1(RESET)], listen=0.2)
    return decode_readback(vals) if vals else None


def run_emu(image, rnd):
    import xp_probe as X
    import sc8850_bench as B
    roms = B.emu_roms(image)
    pokes, peek = messages()
    lines = ['wait 320000'] + sum([[f'midip 0 {m.hex(" ")}', 'wait 640'] for m in pokes], []) + \
            ['wait 3200'] + sum([[f'midip 0 {m.hex(" ")}', 'wait 1600'] for m in peek], []) + ['wait 3200', 'midiout']
    tr = os.path.join(os.path.dirname(roms), 'xp.trace')
    env = dict(os.environ, **({'XP_ROUND': rnd} if rnd != 'trunc' else {}))
    subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True, env=env)
    vals = peek_values(H.replies(l for l in open(tr) if l.startswith('MU')))
    return decode_readback(vals) if vals else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hw', 'emu'])
    ap.add_argument('image', nargs='?')
    ap.add_argument('--keep', action='store_true')
    ap.add_argument('--round', default='trunc')
    a = ap.parse_args()
    cells = run_hw(a.keep) if a.mode == 'hw' else run_emu(a.image, a.round)
    if cells is None:
        sys.exit('no readback reply')
    report(cells)


if __name__ == '__main__':
    main()
