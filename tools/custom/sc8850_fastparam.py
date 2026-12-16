#!/usr/bin/env python3
"""Speed-up of the parameter read / range functions (0x296d52 value, 0x297ce4 range; used by the panel's
display refresh 20 times a second, about 40 checked reads each, 10 % of the CPU at idle). Both are compiled
switches: chains of 'compare the ID with K, branch' over hundreds of IDs, walked from program flash.

At each cut point (the head of such a chain, reached only with 0 <= ID < 32768 in the key register) the
chain is replaced by a table lookup: tools/firmware/sh_dispatch.py follows the chain for every ID from a symbolic
register state and finds where it leaves the chain (the stop) and what it has changed on the way (registers,
T, stack-frame stores). One landing stub per distinct outcome replays those changes and jumps to the stop;
a 32 KB byte table maps the ID to its stub. The dispatcher and the stubs use two registers whose value at
the cut point no outcome reads (found from the walk). Nothing else in the function changes.

    local/venv/bin/python tools/custom/sc8850_fastparam.py            (summary)
    local/venv/bin/python tools/custom/sc8850_fastparam.py --lines    (xptrace progpatch lines)
"""
import collections
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh_dispatch as SD  # noqa: E402

BASE = 0x200000
ORG = 0x2b8000                      # free program flash for the tables and stubs (after the Build 0004 data)
NKEYS = 0x8000
# (cut pc, key register, function start, function end, known registers at the cut {reg: value}, T at the cut)
CUTS = [
    (0x296d92, 4, 0x296d52, 0x297ce4, {}, 1),        # value read, ID >= 0 (the BT/S at 0x296d68 was taken)
    (0x296ec8, 12, 0x296d52, 0x297ce4, {}, None),    # value read, second chain after the call at 0x296ec4
    (0x297d24, 2, 0x297ce4, 0x297fd4, {}, 1),        # range, ID >= 0
]


def rom():
    return bytearray(open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read())


def initial(key, pid, known, t):
    r = ['R%d' % i for i in range(16)]
    r[key] = SD.s16(pid) if key != 4 else pid
    for k, v in known.items():
        r[k] = v
    return {'r': r, 't': t if t is not None else 'T', 'mem': {}}


def walk_all(img, cut, key, known, t):
    out = []
    for pid in range(NKEYS):
        st = initial(key, pid, known, t)
        pc, st, n = SD.walk(img, BASE, cut, st)
        kv = SD.s16(pid) if key != 4 else pid

        def norm(v):    # a value equal to the ID is a copy of the key register (it holds the ID at the cut)
            return 'R%d' % key if isinstance(v, int) and v == kv else v
        r = tuple(norm(v) for v in st['r'])
        mem = tuple(sorted((o, (sz, norm(v))) for o, (sz, v) in st['mem'].items()))
        out.append((pc, r, st['t'], mem, n))
    return out


def refs(v):
    return {v} if isinstance(v, str) else set()


def free_regs(img, outcomes, key):
    """Registers whose value at the cut no outcome reads: not copied or stored, and where left in place,
    dead at the stop (written before read on every path, tools/sh_dispatch.dead_at)."""
    used, cache = set(), {}
    for pc, r, t, mem, n in set(o[:4] + (0,) for o in outcomes):
        for i, v in enumerate(r):
            if isinstance(v, str) and v == 'R%d' % i:
                if (pc, i) not in cache:
                    cache[(pc, i)] = SD.dead_at(img, BASE, pc, i)
                if cache[(pc, i)]:
                    continue
            used |= refs(v)
        for off, (size, v) in mem:
            used |= refs(v)
    return [i for i in range(0, 14) if 'R%d' % i not in used and i != key]


def branch_targets(img, lo, hi):
    """Targets of the PC-relative branches in [lo, hi)."""
    t = set()
    for pc in range(lo, hi, 2):
        w = int.from_bytes(img[pc - BASE:pc - BASE + 2], 'big')
        if w >> 12 == 0x8 and (w >> 8) & 15 in (9, 0xb, 0xd, 0xf):
            t.add(pc + 4 + SD.s8(w & 0xff) * 2)
        elif w >> 12 in (0xa, 0xb):
            d = w & 0xfff
            t.add(pc + 4 + (d - 0x1000 if d & 0x800 else d) * 2)
    return t


class Asm:
    def __init__(self, org):
        self.org, self.w, self.lits = org, [], []

    def pc(self):
        return self.org + 2 * len(self.w)

    def lit32(self, reg, value):
        self.lits.append((len(self.w), value))
        self.w.append(0xd000 | (reg << 8))

    def finish(self):
        while self.pc() % 4:
            self.w.append(0x0009)
        pool = {}
        for at, v in self.lits:
            if v not in pool:
                pool[v] = len(self.w)
                self.w += [(v >> 16) & 0xffff, v & 0xffff]
            slot = pool[v]
            disp = (self.org + 2 * slot - ((self.org + 2 * at) & ~3) - 4) // 4
            assert 0 <= disp < 256, 'literal out of reach'
            self.w[at] |= disp
        return b''.join(x.to_bytes(2, 'big') for x in self.w)


def stub(org, outcome, ra, rb):
    """Code that turns the cut-point state into the outcome's state at its stop pc."""
    pc, r, t, mem, n = outcome
    a = Asm(org)
    # stack-frame stores first (they read cut-point registers), ints through ra
    for off, (size, v) in mem:
        if isinstance(v, int):
            if -128 <= v < 128:
                a.w.append(0xe000 | (ra << 8) | (v & 0xff))
            else:
                a.lit32(ra, v & 0xffffffff)
            src = ra
        else:
            src = int(v[1:])
        if size == 4:
            assert off % 4 == 0 and off < 64
            a.w.append(0x1f00 | (src << 4) | (off // 4))           # mov.l rsrc,@(off,r15)
        else:
            assert off == 0 or src == 0, 'word store needs r0'
            a.w.append(0x2f01 | (src << 4) if off == 0 else 0x81f0 | (off // 2))
    # register copies (from cut-point values), then constants
    copies = [(i, int(v[1:])) for i, v in enumerate(r) if isinstance(v, str) and v != 'R%d' % i]
    # order: a copy that reads register s goes before the copy that overwrites s
    pending = list(copies)
    while pending:
        ready = [c for c in pending if not any(c[0] == p[1] for p in pending if p is not c)]
        assert ready, 'register copy cycle'
        i, s = ready[0]
        pending.remove(ready[0])
        a.w.append(0x6003 | (i << 8) | (s << 4))
    # the jump register: its final value must be settable in the jump's delay slot (an 8-bit constant, a copy
    # of a register the stub leaves alone, or nothing if its final value is unused)
    untouched = {k for k, v in enumerate(r) if v == 'R%d' % k and k not in (ra, rb)}

    def delay_for(k):
        v = r[k]
        if isinstance(v, int):
            return 0xe000 | (k << 8) | (v & 0xff) if -128 <= v < 128 else None
        if v == 'R%d' % k:
            return 0x0009 if k in (ra, rb) else None  # free (dead there): anything goes
        src = int(v[1:])
        return 0x6003 | (k << 8) | (src << 4) if src in untouched else None
    cands = [k for k in [rb, ra] + list(range(1, 14)) if delay_for(k) is not None]
    assert cands, 'no jump register'
    jump_reg = cands[0]
    delay = delay_for(jump_reg)
    for k, v in enumerate(r):
        if k == jump_reg or not isinstance(v, int):
            continue
        if -128 <= v < 128:
            a.w.append(0xe000 | (k << 8) | (v & 0xff))
        else:
            a.lit32(k, v & 0xffffffff)
    if t in (0, 1):
        a.w.append(0x0018 if t else 0x0008)                       # sett / clrt
    a.lit32(jump_reg, pc)
    a.w += [0x402b | (jump_reg << 8), delay]                       # jmp @rj ; (delay)
    return a.finish()


def build(img=None):
    img = img or rom()
    patches, at, report = [], ORG, []
    for cut, key, f0, f1, known, t in CUTS:
        outs = walk_all(img, cut, key, known, t)
        free = free_regs(img, outs, key)
        assert len(free) >= 2, f'{cut:x}: no free registers'
        ra, rb = free[0], free[1]
        kinds = sorted(set(o[:4] for o in outs), key=repr)
        assert len(kinds) < 256
        index = {k: i for i, k in enumerate(kinds)}
        # the hook overwrites [cut, cut + 6) and a 4-aligned literal: nothing may branch there or stop there
        span_end = ((cut + 6 + 3) & ~3) + 4
        bad = {x for x in branch_targets(img, f0, f1) if cut < x < span_end}
        stops_in = {o[0] for o in outs if cut <= o[0] < span_end}
        assert not bad and not stops_in, (hex(cut), bad, stops_in)
        # layout: index table (NKEYS bytes), stub address table, stubs, dispatcher
        idx_at = at
        tab_at = idx_at + NKEYS
        stub_at = tab_at + 4 * len(kinds)
        stubs, addrs = [], []
        p = stub_at
        for k in kinds:
            ex = next(o for o in outs if o[:4] == k)
            code = stub(p, ex, ra, rb)
            stubs.append((p, code))
            addrs.append(p)
            p += len(code) + (-len(code)) % 4
        disp_at = p
        d = Asm(disp_at)
        d.w.append(0x600d | (ra << 8) | (key << 4))                # extu.w rkey,ra
        d.lit32(rb, idx_at)
        d.w += [0x300c | (rb << 8) | (ra << 4),                    # add ra,rb
                0x6000 | (ra << 8) | (rb << 4),                    # mov.b @rb,ra
                0x600c | (ra << 8) | (ra << 4),                    # extu.b ra,ra
                0x4008 | (ra << 8)]                                # shll2 ra
        d.lit32(rb, tab_at)
        d.w += [0x300c | (rb << 8) | (ra << 4),                    # add ra,rb
                0x6002 | (rb << 8) | (rb << 4),                    # mov.l @rb,rb
                0x402b | (rb << 8), 0x0009]                        # jmp @rb ; nop
        dcode = d.finish()
        # hook at the cut
        h = Asm(cut)
        h.lit32(ra, disp_at)
        h.w += [0x402b | (ra << 8), 0x0009]
        hcode = h.finish()
        patches.append((idx_at, bytes(index[o[:4]] for o in outs)))
        patches.append((tab_at, b''.join(x.to_bytes(4, 'big') for x in addrs)))
        patches += stubs
        patches.append((disp_at, dcode))
        patches.append((cut, hcode))
        at = (disp_at + len(dcode) + 15) & ~15
        steps = [o[4] for o in outs[:1024]]
        report.append(f'{cut:x}: key r{key}, free r{ra} r{rb}, {len(kinds)} outcomes, chain steps (IDs 0-1023) '
                      f'mean {sum(steps) / len(steps):.0f} max {max(steps)}; stubs {len(stubs)}, '
                      f'flash {idx_at:x}-{at:x}')
    return patches, report


def lines(patches):
    out = []
    for addr, data in patches:
        for k in range(0, len(data), 64):
            out.append(f'progpatch {addr - BASE + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
    return out


if __name__ == '__main__':
    patches, report = build()
    if '--lines' in sys.argv:
        print('\n'.join(lines(patches)))
    else:
        print('\n'.join(report))
