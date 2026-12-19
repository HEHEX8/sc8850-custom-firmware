#!/usr/bin/env python3
"""A small text assembler for the SH-2 instructions the custom firmware stubs use, so that new stubs can be written as
mnemonics instead of hand-encoded words.

    from sh2asm import assemble
    code = assemble(org, '''
        start:  mov.l   @(4,r14),r1     ; comments after ';' or '!'
                mov     #0x20,r3
                bsr     sub
                nop
                mov.l   #0x1000600,r1   ; a 32-bit literal from the pool after the code
                rts
                nop
    ''')

Operands: rN, #imm (8-bit signed, or any 32-bit value with mov.l #v,rN / mov.w #v,rN through the literal pool),
@rN, @rN+, @-rN, @(disp,rN), @(r0,rN), labels for branches. Branch ranges are checked. Literals go to the end, or to a `.pool` line (put one after an unconditional
branch or rts and its delay slot when the code is longer than the literals' reach).
"""
import re
import struct

R = r'r(1[0-5]|[0-9])'


def _reg(s):
    m = re.fullmatch(R, s)
    assert m, f'register expected: {s}'
    return int(m.group(1))


def _imm(s, labels=None):
    s = s.strip()
    assert s.startswith('#'), s
    return int(s[1:], 0)


# (mnemonic, operand pattern) -> encoder(args) ; patterns use n / m for registers, i for imm8, d for displacement
TWO = {
    'mov': 0x6003, 'add': 0x300c, 'sub': 0x3008, 'and': 0x2009, 'or': 0x200b, 'xor': 0x200a, 'tst': 0x2008,
    'cmp/eq': 0x3000, 'cmp/hs': 0x3002, 'cmp/ge': 0x3003, 'cmp/hi': 0x3006, 'cmp/gt': 0x3007, 'neg': 0x600b,
    'not': 0x6007, 'extu.b': 0x600c, 'extu.w': 0x600d, 'exts.b': 0x600e, 'exts.w': 0x600f, 'mulu.w': 0x200e,
    'mul.l': 0x0007, 'muls.w': 0x200f, 'swap.w': 0x6009, 'swap.b': 0x6008, 'xtrct': 0x200d,
}
ONE = {
    'shll': 0x4000, 'shlr': 0x4001, 'shal': 0x4020, 'shar': 0x4021, 'shll2': 0x4008, 'shlr2': 0x4009,
    'shll8': 0x4018, 'shlr8': 0x4019, 'shll16': 0x4028, 'shlr16': 0x4029, 'rotl': 0x4004, 'rotr': 0x4005,
    'rotcl': 0x4024, 'rotcr': 0x4025, 'dt': 0x4010, 'cmp/pz': 0x4011, 'cmp/pl': 0x4015, 'movt': 0x0029,
}
NONE = {'nop': 0x0009, 'rts': 0x000b, 'rte': 0x002b, 'sett': 0x0018, 'clrt': 0x0008}
IMM_R0 = {'and': 0xc900, 'or': 0xcb00, 'xor': 0xca00, 'tst': 0xc800, 'cmp/eq': 0x8800}
BRANCH8 = {'bt': 0x8900, 'bf': 0x8b00, 'bt/s': 0x8d00, 'bf/s': 0x8f00}
BRANCH12 = {'bra': 0xa000, 'bsr': 0xb000}
SIZE = {'b': 1, 'w': 2, 'l': 4}


def assemble(org, text):
    lines = []
    for raw in text.split('\n'):
        line = re.split(r'[;!]', raw, 1)[0].strip()
        while True:
            m = re.match(r'([A-Za-z_.][\w.]*):\s*(.*)', line)
            if not m:
                break
            lines.append(('label', m.group(1)))
            line = m.group(2).strip()
        if line:
            parts = line.split(None, 1)
            ops = [o.strip() for o in re.split(r',(?![^(]*\))', parts[1])] if len(parts) > 1 else []
            lines.append(('ins', parts[0].lower(), ops))

    words, labels, fix, lits = [], {}, [], []   # fix: (index, kind, target); lits: (index, size, value), not yet placed

    def flush():
        """Place the pending literals here (longs 4-aligned, then words) and resolve their displacements."""
        if not lits:
            return
        if (org + 2 * len(words)) % 4:
            words.append(0x0009)
        pool_l, pool_w = {}, {}
        for _, size, v in lits:
            (pool_l if size == 4 else pool_w).setdefault(v, None)
        for v in pool_l:
            pool_l[v] = org + 2 * len(words)
            words.extend([(v >> 16) & 0xffff, v & 0xffff])
        for v in pool_w:
            pool_w[v] = org + 2 * len(words)
            words.append(v & 0xffff)
        for idx, size, v in lits:
            pc = org + 2 * idx
            d = (pool_l[v] - ((pc + 4) & ~3)) // 4 if size == 4 else (pool_w[v] - (pc + 4)) // 2
            assert 0 <= d < 256, f'literal {v:#x} out of reach: add a .pool nearer'
            words[idx] |= d
        lits.clear()

    in_slot = False                             # the instruction being assembled is a delay slot
    for item in lines:
        if item[0] == 'label':
            assert item[1] not in labels, f'duplicate label {item[1]}'
            labels[item[1]] = org + 2 * len(words)
            continue
        _, mn, ops = item
        if in_slot:
            # A PC-relative load in a delay slot takes its PC from the branch destination (+2) on the SH-1/2/3, not from
            # its own address (the SH-1/SH-2 programming manual, MOV immediate / MOVA): the stock emulator core computed it
            # from the slot's address, so the stub of Build 0024 ran in the emulator and froze the module (round 68).
            assert not (mn == 'mova' or (mn in ('mov.w', 'mov.l') and ops and ops[0].startswith('#'))), \
                f'{mn} {ops}: no PC-relative load in a delay slot (put it before the branch)'
        if mn == '.align':                      # 2026-12-19: 次の命令を 4 の倍数の番地に (ずれていれば nop を 1 つ。跳び先の取り出しを 1 回で済ませる)
            assert not in_slot, '.align in a delay slot'
            if (org + 2 * len(words)) % 4:
                words.append(0x0009)
            continue
        in_slot = mn in ('bt/s', 'bf/s', 'bra', 'bsr', 'jmp', 'jsr', 'rts', 'rte')
        if mn == '.pool':                       # only after an unconditional branch / rts and its delay slot
            flush()
            continue
        w = None
        if mn in NONE:
            assert not ops
            w = NONE[mn]
        elif mn in ONE:
            w = ONE[mn] | _reg(ops[0]) << 8
        elif mn in ('bt', 'bf', 'bt/s', 'bf/s', 'bra', 'bsr'):
            fix.append((len(words), mn, ops[0]))
            w = BRANCH8.get(mn, BRANCH12.get(mn))
        elif mn in ('jmp', 'jsr'):
            m = re.fullmatch(r'@' + R, ops[0])
            w = (0x402b if mn == 'jmp' else 0x400b) | int(m.group(1)) << 8
        elif mn in ('sts.l', 'lds.l') and 'macl' in ops:   # sts.l macl,@-rN / lds.l @rN+,macl
            m = re.fullmatch(r'@-' + R if mn == 'sts.l' else r'@' + R + r'\+', ops[1] if mn == 'sts.l' else ops[0])
            w = (0x4012 if mn == 'sts.l' else 0x4016) | int(m.group(1)) << 8
        elif mn == 'stc' and ops[0] == 'sr':
            w = 0x0002 | _reg(ops[1]) << 8
        elif mn == 'ldc' and ops[1] == 'sr':
            w = 0x400e | _reg(ops[0]) << 8
        elif mn == 'sts' and ops[0] == 'macl':
            w = 0x001a | _reg(ops[1]) << 8
        elif mn == 'sts' and ops[0] == 'pr':          # sts pr,rN (2026-10-21)
            w = 0x002a | _reg(ops[1]) << 8
        elif mn == 'lds' and ops[1] == 'pr':          # lds rN,pr (2026-10-21)
            w = 0x402a | _reg(ops[0]) << 8
        elif mn == 'sts.l' and ops[0] == 'pr':
            m = re.fullmatch(r'@-' + R, ops[1])
            w = 0x4022 | int(m.group(1)) << 8
        elif mn == 'lds.l' and ops[1] == 'pr':
            m = re.fullmatch(r'@' + R + r'\+', ops[0])
            w = 0x4026 | int(m.group(1)) << 8
        elif mn in IMM_R0 and ops[0].startswith('#'):
            assert _reg(ops[1]) == 0, f'{mn} #imm needs r0'
            v = _imm(ops[0])
            assert -128 <= v < 256, v
            w = IMM_R0[mn] | (v & 0xff)
        elif mn in TWO and not ops[0].startswith('#'):
            w = TWO[mn] | _reg(ops[1]) << 8 | _reg(ops[0]) << 4
        elif mn == 'add' and ops[0].startswith('#'):
            v = _imm(ops[0])
            assert -128 <= v < 128, v
            w = 0x7000 | _reg(ops[1]) << 8 | (v & 0xff)
        elif mn == 'mova':
            fix.append((len(words), 'mova', ops[0]))
            w = 0xc700
        elif mn.startswith('mov'):
            w = _mov(mn, ops, words, lits)
        else:
            raise ValueError(f'unknown instruction {mn} {ops}')
        assert w is not None, (mn, ops)
        words.append(w)
    flush()
    if len(words) % 2:
        words.append(0x0009)
    for idx, kind, target in fix:
        pc = org + 2 * idx
        assert target in labels, f'unknown label {target}'
        if kind == 'mova':
            d = (labels[target] - ((pc + 4) & ~3)) // 4
            assert 0 <= d < 256 and labels[target] % 4 == 0, f'mova {target}'
            words[idx] |= d
            continue
        d = (labels[target] - (pc + 4)) // 2
        if kind in BRANCH8:
            assert -128 <= d < 128, f'{kind} {target} out of range ({d})'
            words[idx] |= d & 0xff
        else:
            assert -2048 <= d < 2048, f'{kind} {target} out of range ({d})'
            words[idx] |= d & 0xfff
    return b''.join(struct.pack('>H', x) for x in words), labels


def _mov(mn, ops, words, lits):
    size = SIZE.get(mn[-1]) if '.' in mn else None
    src, dst = ops
    if mn == 'mov' and src.startswith('#'):
        v = _imm(src)
        assert -128 <= v < 128, f'mov #{v}: use mov.l #'
        return 0xe000 | _reg(dst) << 8 | (v & 0xff)
    if src.startswith('#'):                     # mov.l / mov.w #value,rN through the pool
        assert size in (2, 4)
        lits.append((len(words), size, _imm(src)))
        return (0xd000 if size == 4 else 0x9000) | _reg(dst) << 8
    sz = {1: 0, 2: 1, 4: 2}[size]
    if re.fullmatch(R, src):                    # store
        m = _reg(src)
        if dst.startswith('@-'):
            return 0x2004 | sz | _reg(dst[2:]) << 8 | m << 4
        mm = re.fullmatch(r'@\(r0,' + R + r'\)', dst)
        if mm:
            return 0x0004 | sz | int(mm.group(1)) << 8 | m << 4
        mm = re.fullmatch(r'@\((-?\w+),' + R + r'\)', dst)
        if mm:
            disp, n = int(mm.group(1), 0), int(mm.group(2))
            assert disp % size == 0 and 0 <= disp // size < 16, dst
            if size == 4:
                return 0x1000 | n << 8 | m << 4 | disp // 4
            assert m == 0, 'byte / word store with displacement needs r0'
            return (0x8000 if size == 1 else 0x8100) | n << 4 | disp // size
        mm = re.fullmatch(r'@' + R, dst)
        return 0x2000 | sz | int(mm.group(1)) << 8 | m << 4
    n = _reg(dst)                               # load
    mm = re.fullmatch(r'@' + R + r'\+', src)
    if mm:
        return 0x6004 | sz | n << 8 | int(mm.group(1)) << 4
    mm = re.fullmatch(r'@\(r0,' + R + r'\)', src)
    if mm:
        return 0x000c | sz | n << 8 | int(mm.group(1)) << 4
    mm = re.fullmatch(r'@\((-?\w+),' + R + r'\)', src)
    if mm:
        disp, m = int(mm.group(1), 0), int(mm.group(2))
        assert disp % size == 0 and 0 <= disp // size < 16, src
        if size == 4:
            return 0x5000 | n << 8 | m << 4 | disp // 4
        assert n == 0, 'byte / word load with displacement needs r0'
        return (0x8400 if size == 1 else 0x8500) | m << 4 | disp // size
    mm = re.fullmatch(r'@' + R, src)
    assert mm, src
    return 0x6000 | sz | n << 8 | int(mm.group(1)) << 4
