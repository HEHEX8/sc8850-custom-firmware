#!/usr/bin/env python3
"""Disassembler for the SC-8850 effect DSP (Fujitsu MB87837 "LSP") microcode, following the
instruction decode of gearmulator's lspLib (custom_chips/lsp/lsp_program.h, lsp_interpreter.h).

    local/venv/bin/python tools/dsp/lsp_dis.py local/rom/unpacked/lsp/25_Reverb.bin        # listing
    local/venv/bin/python tools/dsp/lsp_dis.py --summary local/rom/unpacked/lsp/index.json  # one line per program

A program word is 24 bits: ii (opcode / write control), rr (memory offset, scaler, slot), cc (coefficient).
  ii & 0xe0: 0x80 MUL, 0xc0/0xe0 special (slot = rr & 0x1f), 0xa0 MAC with |x|, else MAC
  ii & 0x18: the accumulator history value stored to ring[memOffs] before the op (A sat, B sat, A raw)
  ii & 0x07: three ERAM address bits; six of them before an ERAM access build its address
  rr & 0x7f: ring offset (1-4 select an immediate of 1 << 7/12/17/22 instead), rr & 0x80: shift 5 (else 7)
The SC-8850 loader (program ROM 0x271088) writes program word k to LSP host address 0x8a + k, i.e.
program slot 0x0a + k; slots 0-9 and the zero fill are not part of the ROM programs.
"""
import argparse
import json
import os
import sys

SLOTS = {0x0d: 'jmp.neg', 0x0e: 'jmp.nonneg', 0x0f: 'jmp', 0x10: 'eram.write', 0x13: 'tap2+coef1', 0x14: 'coef1',
         0x15: 'coef2', 0x18: 'audio.out', 0x1a: 'eram.read0', 0x1b: 'eram.read1', 0x1c: 'eram.read2',
         0x1d: 'eram.read3', 0x1e: 'audio.in'}
SRC = {0: None, 0x08: 'A', 0x10: 'B', 0x18: 'Araw'}
RATE = 32000.0          # assumed LSP sample rate (the XP output rate in this emulator)
SLOTS_TOTAL, BASE = 384, 0x0a


def load(path):
    b = open(path, 'rb').read()
    if len(b) == 0x200 * 3:      # a whole LSP host image (xptrace dumplsp): program = host 0x80-0x1ff
        return [int.from_bytes(b[3 * a:3 * a + 3], 'big') for a in range(0x80, 0x200)]
    words = [0] * SLOTS_TOTAL
    for k in range(len(b) // 4):
        words[BASE + k] = int.from_bytes(b[4 * k + 1:4 * k + 4], 'big')
    return words


def decode(w):
    if w == 0:
        return {'op': 'skip'}
    ii, rr, cc = w >> 16, (w >> 8) & 0xff, w & 0xff
    scc = cc - 256 if cc & 0x80 else cc
    d = {'ii': ii, 'rr': rr, 'cc': scc, 'mem': rr & 0x7f, 'shift': 5 if rr & 0x80 else 7,
         'src': SRC[ii & 0x18], 'ectl': ii & 7}
    d['imm'] = 2 + d['mem'] * 5 if 1 <= d['mem'] <= 4 else 0
    opc = ii & 0xe0
    if opc == 0x80:
        d['op'] = 'mul'
        d.update(lower=bool(cc & 0x40), accB=bool(cc & 0x10), neg=bool(cc & 4), coef2=bool(cc & 2),
                 replace=bool(cc & 8) and not cc & 0x40)
    elif opc in (0xc0, 0xe0):
        d['op'] = 'special'
        d['slot'] = rr & 0x1f
        d['accB'] = bool(ii & 0x20)
        d['replace'] = bool(rr & 0x20)
    else:
        d['op'] = 'macabs' if opc == 0xa0 else 'mac'
        d['accB'] = bool(ii & 0x40)
        d['replace'] = bool(ii & 0x20) or opc == 0xa0
    return d


def eram(words, pc):
    """(kind, base address, second tap) of the ERAM access at pc, or None (lsp_program.h decodeEram)."""
    d = decode(words[pc])
    if d['op'] != 'special' or d['src'] is None:
        return None
    rd = 0x1a <= d['slot'] <= 0x1d
    wr = d['slot'] == 0x10
    if not (rd or wr):
        return None
    start = pc - (8 if wr else 12)
    if start < 0:
        return None

    def write_start(k):
        e = decode(words[k])
        return e['op'] == 'special' and e['slot'] == 0x10 and e['src'] is None and (words[k] >> 16) & 7 != 0
    # a write's address run follows its start word (slot 0x10, no source), normally 8 back; GTR Multi 3
    # has one instruction more (hardware: no 448 ms delay offset), so take the start word 9 back then
    if wr and start >= 1 and not write_start(start) and write_start(start - 1):
        start -= 1
    ctrl = lambda i: (words[start + i] >> 16) & 7
    second = (ctrl(0) & 6) == 4
    base = 0
    for i in range(1, 7):
        inc = ctrl(i) << ((i - 1) * 3)
        if second:
            inc = 1 if (ctrl(i) == 2 and i == 1) else 0
        if i < 6 or ctrl(i) & 1:
            base += inc
    return ('read' if rd else 'write', base & 0xffff, second)


def text(words, pc):
    d = decode(words[pc])
    if d['op'] == 'skip':
        return 'nop'
    acc = 'B' if d.get('accB') else 'A'
    store = f"ring[{d['mem']:02x}]<-{d['src']}; " if d['src'] and d['op'] != 'special' else ''
    operand = f"#1<<{d['imm']}" if d['imm'] else f"ring[{d['mem']:02x}]"
    k = d['cc'] / (1 << d['shift'])
    if d['op'] in ('mac', 'macabs'):
        verb = '=' if d['replace'] else '+='
        s = f"{store}{acc} {verb} {operand} * {k:+.4f}" + (' (abs)' if d['op'] == 'macabs' else '')
    elif d['op'] == 'mul':
        coef = 'coef2' if d['coef2'] else 'coef1'
        verb = '=' if d['replace'] else '+='
        s = f"{store}{acc} {verb} {'-' if d['neg'] else ''}{operand} * {coef}{'.lo' if d['lower'] else '.hi'} >>{d['shift']}"
    else:
        name = SLOTS.get(d['slot'], f"slot{d['slot']:02x}")
        src = d['src'] or '-'
        s = f"{name} {src}"
        if d['slot'] == 0x10 and d['src'] is None and d['cc'] and pc:
            # also the low byte of the previous word's coefficient (lspLib imm50d0): + ring[prev] * ucc / 2^(8 + shift),
            # so a coefficient is 16 bit = (signed high byte, unsigned low byte) across the two words
            p = decode(words[pc - 1])
            fine = (d['cc'] & 0xff) / (1 << (8 + d['shift']))
            s = f"{acc} += ring[{p['mem']:02x}] * {fine:+.6f} (low byte"
            if p['op'] in ('mac', 'macabs') and p['shift'] == d['shift']:
                s += f"; coefficient {p['cc'] / (1 << p['shift']) + fine:+.6f}"
            s += ')'
        if d['slot'] in (0x0d, 0x0e, 0x0f):
            s += f" -> {((d['cc'] & 0xff) << 1) - 0x80:03x}"
        elif d['slot'] in (0x18, 0x1a, 0x1b, 0x1c, 0x1d, 0x1e) and d['cc']:
            s += f"; {acc} {'=' if d['replace'] else '+='} x * {k:+.4f}"
        e = eram(words, pc)
        if e:
            s += f"  [ERAM {e[0]} @{e[1]:04x}{' +tap2' if e[2] else ''} = {e[1] / RATE * 1000:.1f} ms]"
    return s


def summary(words):
    reads, writes, muls, jumps, ins, outs = [], [], 0, 0, [], []
    for pc in range(SLOTS_TOTAL):
        d = decode(words[pc])
        if d['op'] == 'mul':
            muls += 1
        if d['op'] == 'special':
            if d['slot'] in (0x0d, 0x0e, 0x0f):
                jumps += 1
            if d['slot'] == 0x1e:
                ins.append(pc)
            if d['slot'] == 0x18:
                outs.append(pc)
        e = eram(words, pc)
        if e:
            (reads if e[0] == 'read' else writes).append(e[1])
    n = sum(1 for w in words if w)
    return {'words': n, 'eramReads': len(reads), 'eramWrites': len(writes), 'maxTapMs': round(max(reads, default=0) / RATE * 1000, 1),
            'muls': muls, 'jumps': jumps, 'audioIn': ins, 'audioOut': outs}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('path')
    ap.add_argument('--summary', action='store_true')
    a = ap.parse_args()
    if a.summary:
        ix = json.load(open(a.path))
        root = os.path.dirname(a.path)
        for e in ix['programs']:
            s = summary(load(os.path.join(root, e['file'])))
            users = ','.join(u['efx'] for u in e['usedBy']) or '(unused)'
            print(f"{e['program']:2d} {users[:16]:16s} words {s['words']:3d} eram r{s['eramReads']:2d}/w{s['eramWrites']:2d} "
                  f"max tap {s['maxTapMs']:7.1f} ms  mul {s['muls']:2d} jumps {s['jumps']} in {s['audioIn']} out {s['audioOut']}")
        return
    words = load(a.path)
    for pc in range(SLOTS_TOTAL):
        if words[pc]:
            print(f"{pc:03x}  {words[pc]:06x}  {text(words, pc)}")


if __name__ == '__main__':
    main()
