#!/usr/bin/env python3
"""Disassembler for the Mitsubishi 740 family (6502-based core of the SC-8850's M37640E8 USB/MIDI
sub-MCU). Covers the 6502 subset the 740 keeps plus the 740 additions (BBS/BBC/SEB/CLB on A and
zero page, LDM, BRA, COM, RRF, TST, CLT/SET, JSR/JMP indirect zero page, special-page JSR, MUL/DIV,
WIT/STP).

    local/venv/bin/python tools/firmware/m740_dis.py local/rom/unpacked/submcu_program.bin [--base 0] [--from 470 --to 1090]
"""
import argparse

M = {}
def op(code, name, mode):
    M[code] = (name, mode)

# 6502 subset: mode -> operand size
for base, name in ((0x00, 'ORA'), (0x20, 'AND'), (0x40, 'EOR'), (0x60, 'ADC'), (0x80, 'STA'), (0xa0, 'LDA'), (0xc0, 'CMP'), (0xe0, 'SBC')):
    for off, mode in ((0x01, '(zp,X)'), (0x05, 'zp'), (0x09, '#'), (0x0d, 'abs'), (0x11, '(zp),Y'), (0x15, 'zp,X'), (0x19, 'abs,Y'), (0x1d, 'abs,X')):
        if name == 'STA' and mode == '#':
            continue
        op(base + off, name, mode)
for base, name in ((0x00, 'ASL'), (0x20, 'ROL'), (0x40, 'LSR'), (0x60, 'ROR')):
    op(base + 0x06, name, 'zp'); op(base + 0x0a, name, 'A'); op(base + 0x0e, name, 'abs'); op(base + 0x16, name, 'zp,X'); op(base + 0x1e, name, 'abs,X')
for base, name in ((0xc0, 'DEC'), (0xe0, 'INC')):
    op(base + 0x06, name, 'zp'); op(base + 0x0e, name, 'abs'); op(base + 0x16, name, 'zp,X'); op(base + 0x1e, name, 'abs,X')
op(0x1a, 'DEC', 'A'); op(0x3a, 'INC', 'A')    # 740 family: the reverse of the 65C02
for c, n in ((0x86, 'zp'), (0x8e, 'abs'), (0x96, 'zp,Y')): op(c, 'STX', n)
for c, n in ((0x84, 'zp'), (0x8c, 'abs'), (0x94, 'zp,X')): op(c, 'STY', n)
for c, n in ((0xa2, '#'), (0xa6, 'zp'), (0xae, 'abs'), (0xb6, 'zp,Y'), (0xbe, 'abs,Y')): op(c, 'LDX', n)
for c, n in ((0xa0, '#'), (0xa4, 'zp'), (0xac, 'abs'), (0xb4, 'zp,X'), (0xbc, 'abs,X')): op(c, 'LDY', n)
for c, n in ((0xe0, '#'), (0xe4, 'zp'), (0xec, 'abs')): op(c, 'CPX', n)
for c, n in ((0xc0, '#'), (0xc4, 'zp'), (0xcc, 'abs')): op(c, 'CPY', n)
op(0x24, 'BIT', 'zp'); op(0x2c, 'BIT', 'abs')
for c, n in ((0x10, 'BPL'), (0x30, 'BMI'), (0x50, 'BVC'), (0x70, 'BVS'), (0x90, 'BCC'), (0xb0, 'BCS'), (0xd0, 'BNE'), (0xf0, 'BEQ'), (0x80, 'BRA')):
    op(c, n, 'rel')
op(0x4c, 'JMP', 'abs'); op(0x6c, 'JMP', '(abs)'); op(0x20, 'JSR', 'abs')
for c, n in ((0x00, 'BRK'), (0x40, 'RTI'), (0x60, 'RTS'), (0x08, 'PHP'), (0x28, 'PLP'), (0x48, 'PHA'), (0x68, 'PLA'), (0x18, 'CLC'), (0x38, 'SEC'),
             (0x58, 'CLI'), (0x78, 'SEI'), (0xb8, 'CLV'), (0xd8, 'CLD'), (0xf8, 'SED'), (0xaa, 'TAX'), (0x8a, 'TXA'), (0xa8, 'TAY'), (0x98, 'TYA'),
             (0xba, 'TSX'), (0x9a, 'TXS'), (0xca, 'DEX'), (0x88, 'DEY'), (0xe8, 'INX'), (0xc8, 'INY'), (0xea, 'NOP'),
             (0x12, 'CLT'), (0x32, 'SET'), (0x42, 'STP'), (0xc2, 'WIT')):
    op(c, n, '')
# 740 additions
for i in range(8):
    op((i << 5) | 0x03, f'BBS {i},A', 'rel'); op((i << 5) | 0x13, f'BBC {i},A', 'rel')
    op((i << 5) | 0x07, f'BBS {i},', 'zp,rel'); op((i << 5) | 0x17, f'BBC {i},', 'zp,rel')
    op((i << 5) | 0x0b, f'SEB {i},A', ''); op((i << 5) | 0x1b, f'CLB {i},A', '')
    op((i << 5) | 0x0f, f'SEB {i},', 'zp'); op((i << 5) | 0x1f, f'CLB {i},', 'zp')
op(0x3c, 'LDM', '#,zp'); op(0x44, 'COM', 'zp'); op(0x82, 'RRF', 'zp'); op(0x64, 'TST', 'zp')
op(0x02, 'JSR', '(zp)'); op(0xb2, 'JMP', '(zp)'); op(0x22, 'JSR', '\\sp'); op(0x62, 'MUL', 'zp,X'); op(0xe2, 'DIV', 'zp,X')
SIZE = {'': 1, 'A': 1, '#': 2, 'zp': 2, 'zp,X': 2, 'zp,Y': 2, '(zp,X)': 2, '(zp),Y': 2, '(zp)': 2, '\\sp': 2, 'rel': 2,
        'abs': 3, 'abs,X': 3, 'abs,Y': 3, '(abs)': 3, 'zp,rel': 3, '#,zp': 3}


def decode(b, pc, base):
    """(text, size, targets) for the instruction at address pc."""
    i = pc - base
    c = b[i]
    if c not in M:
        return f'.byte ${c:02x}', 1, []
    name, mode = M[c]
    n = SIZE[mode]
    o = b[i + 1:i + n]
    t = []
    if mode in ('', 'A'):
        txt = name + (' A' if mode == 'A' and not name.endswith(',A') else '')
    elif mode == '#':
        txt = f'{name} #${o[0]:02x}'
    elif mode == 'rel':
        d = o[0] - 256 if o[0] & 0x80 else o[0]
        tgt = pc + 2 + d
        t.append(tgt)
        txt = f'{name} ${tgt:04x}' if not name.endswith(',A') else f'{name} ${tgt:04x}'
    elif mode == 'zp,rel':
        d = o[1] - 256 if o[1] & 0x80 else o[1]
        tgt = pc + 3 + d
        t.append(tgt)
        txt = f'{name}${o[0]:02x} ${tgt:04x}'
    elif mode == '#,zp':
        txt = f'{name} #${o[0]:02x},${o[1]:02x}'
    elif mode in ('abs', 'abs,X', 'abs,Y', '(abs)'):
        a = o[0] | (o[1] << 8)
        if name in ('JMP', 'JSR') and mode == 'abs':
            t.append(a)
        txt = f'{name} ' + mode.replace('abs', f'${a:04x}')
    elif mode == '\\sp':
        a = 0xff00 | o[0]
        txt = f'{name} \\${a:04x}'
    else:
        txt = f'{name}' + ('' if name.endswith(',') else ' ') + mode.replace('zp', f'${o[0]:02x}')
    return txt, n, t


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path')
    ap.add_argument('--base', default='0')
    ap.add_argument('--from', dest='frm', default=None)
    ap.add_argument('--to', default=None)
    a = ap.parse_args()
    b = open(a.path, 'rb').read()
    base = int(a.base, 16)
    pc = int(a.frm, 16) if a.frm else base
    end = int(a.to, 16) if a.to else base + len(b)
    while pc < end:
        txt, n, _ = decode(b, pc, base)
        print(f'{pc:04x}  {b[pc - base:pc - base + n].hex(" "):9}  {txt}')
        pc += n


if __name__ == '__main__':
    main()


def explore(b, base, entries):
    """Recursive descent: returns {addr: (text, size)} of reached instructions and the set of call targets."""
    seen, calls, todo = {}, set(), list(entries)
    while todo:
        pc = todo.pop()
        while base <= pc < base + len(b) and pc not in seen:
            txt, n, t = decode(b, pc, base)
            seen[pc] = (txt, n)
            name = txt.split()[0]
            if name == 'JSR' and t:
                calls.add(t[0])
            todo += [x for x in t if x not in seen]
            if name in ('RTS', 'RTI', 'JMP', 'BRA', 'STP') or txt.startswith('.byte'):
                break
            pc += n
    return seen, calls
