#!/usr/bin/env python3
"""コンパイルされた switch (1 つのレジスターについての比べと分岐の連なり) を、場合の値ごとに、小さな
SH-2 の解釈器でたどる。切った所から、振り分けの一部でない最初の命令まで
(PC 相対の定数以外のメモリーの読み書き、呼び出し、分からない値の上での何か)。

    walk(rom, base, start, state) -> (stop pc, final state, steps)

state: {'r': [16 個の値], 't': 値}。値は int (分かっている) か str (記号: 切った所でのそのレジスターの値、
例 'R5'、または 'X' = ごみ)。tools/custom/sc8850_fastparam.py が使う。
"""

M32 = 0xffffffff


def s32(v):
    v &= M32
    return v - (1 << 32) if v & 0x80000000 else v


def s16(v):
    v &= 0xffff
    return v - 0x10000 if v & 0x8000 else v


def s8(v):
    v &= 0xff
    return v - 0x100 if v & 0x80 else v


class Stop(Exception):
    pass


def known(*vals):
    for v in vals:
        if not isinstance(v, int):
            raise Stop()


def step(rom, base, pc, st):
    """pc の命令を 1 つ。('next', pc') を返すか Stop を投げる。遅延スロットは分岐の中で走らせる。"""
    w = int.from_bytes(rom[pc - base:pc - base + 2], 'big')
    r = st['r']
    n, m = (w >> 8) & 15, (w >> 4) & 15
    hi, lo4, lo8 = w >> 12, w & 15, w & 0xff

    def slot():
        nxt = pc + 2
        w2 = int.from_bytes(rom[nxt - base:nxt - base + 2], 'big')
        if w2 >> 12 in (0x8, 0xa, 0xb) or (w2 & 0xf0ff) in (0x402b, 0x400b, 0x0023, 0x0003) or w2 == 0x000b:
            raise Stop()
        res = step(rom, base, nxt, st)
        if res != nxt + 2:
            raise Stop()

    if w == 0x0009:
        return pc + 2
    # スタックの枠への格納 / 読み込み (r15 は枠の指し手で、振り分けでは変わらない): st['mem'] に
    # {バイトの位置: (大きさ, 値)} で記録し、着いた先の stub が繰り返す
    mem = st.setdefault('mem', {})
    if hi == 0x1 and n == 15:                      # mov.l rm,@(4d,r15)
        mem[lo4 * 4] = (4, r[m])
        return pc + 2
    if hi == 0x2 and n == 15 and lo4 in (0x2, 0x1):  # mov.l / mov.w rm,@r15
        mem[0] = (4 if lo4 == 2 else 2, r[m])
        return pc + 2
    if w >> 8 == 0x81 and m == 15:                  # mov.w r0,@(2d,r15)
        mem[lo4 * 2] = (2, r[0])
        return pc + 2
    if hi == 0x5 and m == 15:                      # mov.l @(4d,r15),rn
        e = mem.get(lo4 * 4)
        if not e or e[0] != 4:
            raise Stop()
        r[n] = e[1]
        return pc + 2
    if hi == 0x6 and m == 15 and lo4 in (0x2, 0x1):  # mov.l / mov.w @r15,rn
        e = mem.get(0)
        if not e or e[0] != (4 if lo4 == 2 else 2):
            raise Stop()
        v = e[1]
        r[n] = v if lo4 == 2 or not isinstance(v, int) else s16(v)
        if lo4 == 1 and not isinstance(v, int):
            raise Stop()
        return pc + 2
    if w >> 8 == 0x85 and m == 15:                  # mov.w @(2d,r15),r0
        e = mem.get(lo4 * 2)
        if not e or e[0] != 2 or not isinstance(e[1], int):
            raise Stop()
        r[0] = s16(e[1])
        return pc + 2
    if w == 0x0018:
        st['t'] = 1
        return pc + 2
    if w == 0x0008:
        st['t'] = 0
        return pc + 2
    if hi == 0x6 and lo4 in (0x3, 0xf, 0xe, 0xd, 0xc, 0xb, 0xa):
        v = r[m]
        if lo4 == 0x3:
            r[n] = v
        else:
            known(v)
            r[n] = {0xf: s16(v), 0xe: s8(v), 0xd: v & 0xffff, 0xc: v & 0xff, 0xb: s32(-v), 0xa: None}[lo4]
            if r[n] is None:
                raise Stop()
        return pc + 2
    if hi == 0xe:
        r[n] = s8(lo8)
        return pc + 2
    if hi == 0x9:
        a = pc + 4 + lo8 * 2
        r[n] = s16(int.from_bytes(rom[a - base:a - base + 2], 'big'))
        return pc + 2
    if hi == 0xd:
        a = ((pc + 4) & ~3) + lo8 * 4
        r[n] = s32(int.from_bytes(rom[a - base:a - base + 4], 'big'))
        return pc + 2
    if hi == 0x7:
        known(r[n])
        r[n] = s32(r[n] + s8(lo8))
        return pc + 2
    if hi == 0x3 and lo4 in (0x0, 0x2, 0x3, 0x6, 0x7, 0xc, 0x8):
        a, b = r[n], r[m]
        known(a, b)
        if lo4 == 0x0:
            st['t'] = int(a == b)
        elif lo4 == 0x2:
            st['t'] = int((a & M32) >= (b & M32))
        elif lo4 == 0x3:
            st['t'] = int(a >= b)
        elif lo4 == 0x6:
            st['t'] = int((a & M32) > (b & M32))
        elif lo4 == 0x7:
            st['t'] = int(a > b)
        elif lo4 == 0xc:
            r[n] = s32(a + b)
        elif lo4 == 0x8:
            r[n] = s32(a - b)
        return pc + 2
    if w >> 8 == 0x88:
        known(r[0])
        st['t'] = int(r[0] == s8(lo8))
        return pc + 2
    if w >> 8 == 0xc9:
        known(r[0])
        r[0] = r[0] & lo8
        return pc + 2
    if hi == 0x2 and lo4 == 0x9:
        known(r[n], r[m])
        r[n] = s32(r[n] & r[m])
        return pc + 2
    if hi == 0x4 and lo8 in (0x11, 0x15, 0x21, 0x20, 0x00, 0x01, 0x08, 0x09, 0x18, 0x19, 0x28, 0x29):
        v = r[n]
        known(v)
        if lo8 == 0x11:
            st['t'] = int(v >= 0)
        elif lo8 == 0x15:
            st['t'] = int(v > 0)
        elif lo8 == 0x21:
            st['t'], r[n] = v & 1, s32(v >> 1)
        elif lo8 in (0x20, 0x00):
            st['t'], r[n] = (v >> 31) & 1, s32(v << 1)
        elif lo8 == 0x01:
            st['t'], r[n] = v & 1, (v & M32) >> 1
        else:
            sh = {0x08: 2, 0x18: 8, 0x28: 16}.get(lo8)
            if sh:
                r[n] = s32(v << sh)
            else:
                r[n] = s32((v & M32) >> {0x09: 2, 0x19: 8, 0x29: 16}[lo8])
        return pc + 2
    if hi == 0x8 and n in (0x9, 0xb, 0xd, 0xf):
        t = st['t']
        known(t)
        want = 1 if n in (0x9, 0xd) else 0
        dest = pc + 4 + s8(lo8) * 2
        if n in (0xd, 0xf):
            slot()
        if t == want:
            return dest
        return pc + 4 if n in (0xd, 0xf) else pc + 2
    if hi == 0xa:
        d = w & 0xfff
        d = d - 0x1000 if d & 0x800 else d
        slot()
        return pc + 4 + d * 2
    raise Stop()


def walk(rom, base, start, state, limit=4000):
    pc, steps = start, 0
    while steps < limit:
        snap = {'r': list(state['r']), 't': state['t'], 'mem': dict(state.get('mem', {}))}
        try:
            pc2 = step(rom, base, pc, state)
        except Stop:
            state['r'], state['t'], state['mem'] = snap['r'], snap['t'], snap['mem']
            return pc, state, steps
        pc, steps = pc2, steps + 1
    raise RuntimeError('振り分けが終わらなかった')


def defuse(w):
    """命令の語の (読むレジスター, 書くレジスター, 種類)。種類: 'seq'、'br' (条件つきの分岐、
    変位 / disp)、'bras' (遅延つきの条件分岐)、'bra'、'ret' (rts)、'jmp' / 'call' (レジスターでの跳び / 呼び出し)、None は分からない。"""
    n, m = (w >> 8) & 15, (w >> 4) & 15
    hi, lo4, lo8 = w >> 12, w & 15, w & 0xff
    if w == 0x0009 or w in (0x0008, 0x0018):
        return set(), set(), 'seq'
    if w == 0x000b:
        return {0}, set(), 'ret'
    if hi == 0x6:
        if lo4 in (0x3, 0xf, 0xe, 0xd, 0xc, 0xb, 0xa, 0x7, 0x8, 0x9):
            return {m}, {n}, 'seq'
        if lo4 in (0x0, 0x1, 0x2):
            return {m}, {n}, 'seq'
        if lo4 in (0x4, 0x5, 0x6):
            return {m}, {n, m}, 'seq'
    if hi in (0xe, 0x9, 0xd):
        return set(), {n}, 'seq'
    if hi == 0x7:
        return {n}, {n}, 'seq'
    if hi == 0x3:
        if lo4 in (0x0, 0x2, 0x3, 0x6, 0x7):
            return {n, m}, set(), 'seq'
        return {n, m}, {n}, 'seq'
    if hi == 0x2:
        if lo4 in (0x0, 0x1, 0x2):
            return {n, m}, set(), 'seq'
        if lo4 in (0x4, 0x5, 0x6):
            return {n, m}, {n}, 'seq'
        if lo4 in (0x8, 0xc):
            return {n, m}, set(), 'seq'
        return {n, m}, {n}, 'seq'
    if hi == 0x1:
        return {n, m}, set(), 'seq'
    if hi == 0x5:
        return {m}, {n}, 'seq'
    if hi == 0x0 and lo4 in (0x4, 0x5, 0x6):
        return {0, n, m}, set(), 'seq'
    if hi == 0x0 and lo4 in (0xc, 0xd, 0xe):
        return {0, m}, {n}, 'seq'
    if hi == 0x8:
        if n in (0x0, 0x1):
            return {0, m}, set(), 'seq'
        if n in (0x4, 0x5):
            return {m}, {0}, 'seq'
        if n == 0x8:
            return {0}, set(), 'seq'
        if n in (0x9, 0xb):
            return set(), set(), 'br'
        if n in (0xd, 0xf):
            return set(), set(), 'bras'
    if hi == 0xc and n in (0x8, 0x9, 0xa, 0xb):
        return {0}, ({0} if n != 0x8 else set()), 'seq'
    if hi == 0xa:
        return set(), set(), 'bra'
    if hi == 0x4:
        if lo8 in (0x0b, 0x2b):
            return set(range(16)), set(range(8)), 'call' if lo8 == 0x0b else 'jmp'
        if lo8 in (0x11, 0x15):
            return {n}, set(), 'seq'
        if lo8 in (0x00, 0x01, 0x20, 0x21, 0x08, 0x09, 0x18, 0x19, 0x28, 0x29, 0x04, 0x05, 0x24, 0x25, 0x10):
            return {n}, {n}, 'seq'
        if lo8 in (0x22, 0x12, 0x02):
            return {n}, {n}, 'seq'
        if lo8 in (0x26, 0x16, 0x06, 0x07, 0x17, 0x27):
            return {n}, {n}, 'seq'
        if lo8 in (0x2a, 0x1a, 0x0a, 0x0e, 0x1e, 0x2e):
            return {n}, set(), 'seq'
    if hi == 0x0 and lo8 in (0x2a, 0x1a, 0x0a, 0x02, 0x12, 0x22, 0x29):
        return set(), {n}, 'seq'
    if hi == 0xb:
        return set(range(16)), set(range(8)), 'call'
    return None, None, None


def dead_at(rom, base, pc, reg, depth=200, seen=None):
    """True when every path from pc writes reg before reading it (calls and returns: R1-R7 count as dead
    at a call (caller-saved scratch is clobbered by the callee, arguments R4-R7 excepted) and R1-R3 at rts)."""
    seen = set() if seen is None else seen
    while depth > 0:
        if pc in seen:
            return True
        seen.add(pc)
        w = int.from_bytes(rom[pc - base:pc - base + 2], 'big')
        rd, wr, kind = defuse(w)
        if kind is None:
            return False
        if kind in ('bras', 'bra', 'ret', 'jmp', 'call'):
            # 遅延スロットが先に走る
            w2 = int.from_bytes(rom[pc + 2 - base:pc + 4 - base], 'big')
            rd2, wr2, k2 = defuse(w2)
            if k2 != 'seq':
                return False
            if kind in ('call', 'jmp'):
                if reg in rd2 or reg in (4, 5, 6, 7) or kind == 'jmp':
                    return reg in wr2 and reg not in rd2
                return reg in (1, 2, 3) or reg in wr2
            if kind == 'ret':
                if reg in wr2 and reg not in rd2:
                    return True
                return reg not in rd2 and 1 <= reg <= 7   # 呼び出し側が退避する。r8-r14 は残らなければならず、r0 は結果
            if reg in rd2:
                return False
            if reg in wr2:
                return True
        if kind not in ('bras', 'bra', 'ret', 'jmp', 'call'):
            if reg in rd:
                return False
            if reg in wr:
                return True
        if kind == 'seq':
            pc += 2
        elif kind == 'br':
            dest = pc + 4 + s8(w & 0xff) * 2
            if not dead_at(rom, base, dest, reg, depth - 1, set(seen)):
                return False
            pc += 2
        elif kind == 'bras':
            dest = pc + 4 + s8(w & 0xff) * 2
            if not dead_at(rom, base, dest, reg, depth - 1, set(seen)):
                return False
            pc += 4
        elif kind == 'bra':
            d = w & 0xfff
            pc = pc + 4 + (d - 0x1000 if d & 0x800 else d) * 2
        depth -= 1
    return False
