#!/usr/bin/env python3
"""Disassembler for the effects DSP inside the XP tone chips (SC-8850 system Reverb / Chorus /
Delay), following gearmulator's decoder (custom_chips/xp/xp_dsp_program.cpp). Input: a dump from
xptrace 'dumpxpdsp' (288 PRAM words u32 BE, then 288 CRAM words u16 BE).

    local/venv/bin/python tools/dsp/xp_dsp_dis.py local/rom/unpacked/xpdsp/xp1_boot.bin [--eram-base 2000]

Slot word (PRAM, low 28 bits): io 25-27, ERAM field 16-24 (bit 8 write, bit 7 read / write-acc;
the 16-bit ERAM offset of a command = previous slot's ERAM field low 7 bits << 9 | this field),
store 14-15 (1 load IRAM, 2 store ERAM read latch, 3 store accumulator), IRAM address 6-13,
op 0-5 (mode = op >> 4, function = op & 15). CRAM: the coefficient (signed 14 bit << {0,1,2,4},
1.0 = 8192) or the immediate / branch / parallel-op control.
"""
import argparse
import struct

MULIN = ['fb', 'acc', 'iram', 'eram']
PAR_ALU = ['acc+mul+iram', 'hold', 'acc+iram', 'acc+mul', 'iram', 'mul', '-acc', 'iram-acc', 'mul-acc', 'iram+mul',
           'min(acc,iram)', 'max(acc,iram)', 'iram+mul-acc', 'acc+mul-iram', 'mul-iram-acc', 'mul-iram']
SHIFTS = [0, 1, 2, 4]
PRIM = {2: 'acc+iram', 3: 'acc+mul', 4: 'iram', 5: 'mul', 6: '-acc', 7: 'iram-acc', 8: 'mul-acc', 9: 'iram+mul',
        10: 'min(acc,iram)', 11: 'max(acc,iram)'}


def sext(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def iram(addr):
    if addr < 0x40:
        return f'mix[{addr:02x}]'
    if addr < 0x80:
        return f'proc[{addr & 0x3f:02x}]'
    if addr < 0xc0:
        return f'{"i2" if addr & 0x20 else "i1"}[{0x20 + (addr & 0x1f):02x}]'
    return f'i3[{addr & 0x3f:02x}]'


def load(path):
    b = open(path, 'rb').read()
    pram = [struct.unpack('>I', b[4 * i:4 * i + 4])[0] for i in range(288)]
    cram = [struct.unpack('>H', b[1152 + 2 * i:1154 + 2 * i])[0] for i in range(288)]
    return pram, cram


def slot(pram, cram, pc, st):
    """st: {'pending': None | (write, src, high)} carried from slot to slot (the two-word ERAM command)."""
    w = pram[pc] & 0x0fffffff
    c = cram[pc]
    io = (w >> 25) & 7
    er = (w >> 16) & 0x1ff
    store = (w >> 14) & 3
    mem = (w >> 6) & 0xff
    op = w & 0x3f
    mode, fn = op >> 4, op & 15
    parts = []
    if st.get('pending'):
        wr, src, hi = st['pending']
        off = (hi << 9) | er
        parts.append(f"ERAM {'write(' + src + ')' if wr else 'read'} @{off:04x}")
        st['pending'] = None
        st.setdefault('accesses', []).append((pc, 'write' if wr else 'read', off))
    elif er & 0x180:
        st['pending'] = (bool(er & 0x100), 'acc' if er & 0x80 else 'iram latch', er & 0x7f)
        parts.append('ERAM arm')
    if store == 1:
        parts.append(f'load {iram(mem)}')
    elif store == 2:
        parts.append(f'{iram(mem)} <- eramlatch')
    elif store == 3:
        parts.append(f'{iram(mem)} <- acc')
    if fn:
        if fn <= 12:
            k = sext(c & 0x3fff, 14) * (1 << SHIFTS[c >> 14]) / 8192
            mul = f'{MULIN[mode]}*{k:+.4f}'
            if fn == 1:
                alu = f'mul={mul}'
            elif fn == 12:
                alu = {2: f'acc+({mul})>>13', 3: f'({mul})>>13'}.get(mode, f'hold (mul {mul})')
            else:
                alu = PRIM[fn].replace('mul', mul)
            parts.append('acc = ' + alu)
        else:
            parts.append(f'fn{fn:x} mode{mode} imm {c:04x}')
    elif op == 0x10:
        parts.append(f'branch ctl {(c >> 8) & 0x3f:02x} -> {c & 0xff}')
    elif op == 0x20:
        parts.append('indexed ERAM read')
    elif op == 0x30:
        a = PAR_ALU[c & 15]
        if c & 0x200:
            f = ['acclo12', 'acc?', 'f2', 'f3'][(c >> 6) & 3]
            a = a.replace('mul', f'{MULIN[(c >> 4) & 3]}*{f}')
        parts.append('acc = ' + a + ' (par)')
    if io:
        parts.append(f'io{io}')
    return '; '.join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path')
    a = ap.parse_args()
    pram, cram = load(a.path)
    st = {}
    for pc in range(288):
        t = slot(pram, cram, pc, st)
        if pram[pc] == 0 and cram[pc] == 0:
            continue
        print(f'{pc:3d}  {pram[pc]:08x} {cram[pc]:04x}  {t}')


if __name__ == '__main__':
    main()
