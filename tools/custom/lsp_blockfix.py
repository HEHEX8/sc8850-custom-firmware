#!/usr/bin/env python3
"""Fix the insertion EFX's input DC blockers at the source (bug candidate #14, LSP side).

Almost every SC-8850 EFX program (65 programs, ~110 places) has the same leaky DC blocker:

    k-5  A = R[s]                      state s
    k-4  R75 <- x;  A += R75 * 0.9922  y = s + 0.998 x (with the fine term at k-3)
    k-3  A += (R75 * u) >> 15          (imm50 fine tune)
    k-2  -                             (free word)
    k-1  A = R[s]
    k    R[t] <- y;  A += R[t] * -1/128   floor(-y/128)
    k+1  A += (R[t] * 0x80) >> 15        floor(y/256)      -> s + L(y), L = floor(-y/128) + floor(y/256)
    k+4  R[s-1] <- A                   the new state (read 3 instructions back, i.e. after k+1)

The LSP shifts toward minus infinity: for y > 0, L <= -1 and s returns to 0; for y in -256..-129, the two
terms cancel and s stops, for -128..-1, L = -1 drifts s down into that band. So the blocker's output
y keeps a small negative DC with no input, which the effect's later stages (a compressor at full gain at
silence, distortion) can amplify to -42 dBFS.

The fix makes the negative side the mirror of the positive one: L + 2 when y < 0 (= -L(-y) except at
exact multiples of 128, where it is one LSP unit more). The extra instructions go to a block in the
program's free tail, reached by a jump from the free word k-2 (k-1 runs in the jump's delay slot, so
every instruction sees the same accumulator history as before):

    X0  orig k              X1  orig k+1             X2  A = R[t] * 1.0        X3  -
    X4  R[s-1] <- A (s+L)   X5  jmp.nonneg A (y) -> X8                         X6  A = R[s-1] * 1.0
    X7  A += 2              X8  jmp -> k+2            X9  - (delay slot)

The original store at k+4 then reads the corrected value (three instructions back is X9). The free tail
starts with a jump to the framework at 0x170, so the blocks run only when called.

    local/venv/bin/python tools/custom/lsp_blockfix.py check        # every program: sites, idle and noise tests (lsp_sim)

2026-10-04 (Builds 0017+): patch3() replaces patch(). What was learned from Builds 0005 / 0016 on the hardware:
  - the LSP has TWO delay slots after a jump word (confirmed: the Build 0005 render of demo 01 under that model matches
    the hardware capture, 57 Hz line at -34.7 dB in both). The k-2 entry above ran k as a delay slot and again in the
    block (floor(-y/128) twice);
  - every ERAM address is built from bits 16-18 of the 13 instructions actually executed before the transfer, so an
    inserted block shifts them. fit_windows() gives the block's own words the bits of the stock words they displace;
  - only encodings the stock programs use: jmp = 0xc86f.. / 0xc86e.., "A = 2" = 0x200102, "A += R[x] * 1.0" = 0x00xx20.
block3: entered from a free word after the state store (or re-doing the store), reads y (or a positive copy) and the
state cell, adds 2 when y < 0; the same under one or two delay slots. With a scratch ring cell it saves / restores A.
block4: entered from k-2 (two delay slots), for template-A blockers block3 cannot reach.
2026-10-08 (round 85, hardware LSP readback): a stock conditional jump has ONE delay slot, and the jump word itself writes A
(A = src * its destination byte, replace). The blocks here were made under the two-slot, A-unchanged model; the ones kept
(LSP_KEEP) are confirmed on the hardware and give the same result under the new emulator rules. New corrections: never let
a store read A from before a jump (hand60 recomputes A after it). inplace3: the correction in
free words of the program, for programs whose tail is full.
"""
import json
import os
import random
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from lsp_sim import Lsp, decode, S_RD0, S_WLATCH  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LSPDIR = os.path.join(ROOT, 'local', 'rom', 'unpacked', 'lsp')
BASE, LAST = 0x0a, 0x16f           # program words load at slot 0x0a ..; the framework starts at 0x170
FRAMEWORK = 0x170


def protected(n):
    """Program slots the firmware rewrites with parameter values (local/analysis/lsp_params.json, by the EFX
    types that use program n): never used for jumps or corrections, even when the ROM word is zero."""
    idx = json.load(open(os.path.join(LSPDIR, 'index.json')))['programs']
    types = [u['type'] for p in idx if p['program'] == n for u in p['usedBy']]
    P = json.load(open(os.path.join(ROOT, 'local', 'analysis', 'lsp_params.json')))
    out = set()
    for t in types:
        for v in P.get(t, {}).get('params', {}).values():
            out |= {int(x, 16) for x in v['slots']}
            out |= {int(x, 16) for x in v.get('eramTaps', {})}
    return out


def eram_windows(words):
    """Program slots inside an ERAM transfer's control window (the 12 instructions up to a read, 8 up to a write).
    The LSP builds the ERAM address from the control bits of the instructions it actually executes, so a jump or a
    changed word in a window corrupts the address on the hardware (Build 0005: Lo-Fi 1 latched into a saturated
    2823 Hz tone). lsp_sim / the emulator take the window statically from the slots and did not show it."""
    img = [0] * BASE + list(words)
    L = Lsp(img)
    out = set()
    for pc, o in enumerate(L.ins):
        if getattr(o, 'eread', False) or getattr(o, 'ewrite', False):
            out |= set(range(pc - (12 if o.eread else 8), pc + 1))
    return out


def programs():
    idx = json.load(open(os.path.join(LSPDIR, 'index.json')))['programs']
    out = []
    for p in idx:
        b = open(os.path.join(LSPDIR, p['file']), 'rb').read()
        w = [int.from_bytes(b[4 * k + 1:4 * k + 4], 'big') for k in range(len(b) // 4)]
        out.append((p['program'], p['usedBy'][0]['efx'] if p['usedBy'] else p['file'], w))
    return out


def framework():
    """Slots 0-9 and 0x170-0x17a as the firmware writes them (from a live dump: identical for every type)."""
    w = Lsp.read_dumplsp(os.path.join(ROOT, 'local', 'builds', 'lsp_framework.dump'))
    return w[:BASE], w[FRAMEWORK:]


def is_mac(w):
    return w and (w >> 16) & 0xe0 not in (0x80, 0xc0, 0xe0)


def is_imm50(w):
    return w and (w >> 16) & 0xe0 in (0xc0, 0xe0) and (w >> 8) & 0x1f == 0x10 and (w >> 16) & 0x18 == 0


def find_sites(words, protect=frozenset()):
    """Template-A blockers in a program image (slot-indexed list). Returns (k, s, t, reason or None)."""
    sites = []
    for k in range(6, len(words) - 5):
        a, b = words[k], words[k + 1]
        if not (is_mac(a) and a & 0xff == 0xff and is_imm50(b) and b & 0xff == 0x80):
            continue
        t = (a >> 8) & 0x7f
        ld = words[k - 1]
        s = (ld >> 8) & 0x7f
        why = None
        if words[k - 2] != 0 or k - 2 in protect:
            why = 'k-2 not free'
        elif not (is_mac(ld) and (ld >> 16) & 0x20 and (ld >> 16) & 0x18 == 0 and ld & 0xff == 0x20 and ld & 0x8000):
            why = 'k-1 is not A = R[s] * 1.0'
        elif (a >> 16) & 0x18 != 0x08 or (a >> 16) & 0x40:
            why = 'k does not store A'
        elif (a >> 16) & 7 or (b >> 16) & 7:
            why = 'ERAM address bits on a moved word'
        else:
            st = words[k + 4]
            if not (is_mac(st) and (st >> 16) & 0x18 == 0x08 and (st >> 8) & 0x7f == (s - 1) & 0x7f and st & 0xff == 0):
                why = 'no state store at k+4'
            elif (k + 2) % 2 and not movable_delay(words[k + 2]):
                why = 'return address k+2 odd and k+2 cannot run in the delay slot'
            else:
                for j in (k + 2, k + 3):
                    if words[j] and (words[j] >> 16) & 0x08 and (words[j] >> 16) & 0xe0 not in (0x80,) and (words[j] >> 16) & 0x18 in (0x08, 0x18):
                        if not ((words[j] >> 16) & 0xe0 in (0xc0, 0xe0) and 0x1a <= (words[j] >> 8) & 0x1f <= 0x1d):
                            why = 'k+2/k+3 read A history'
        sites.append((k, s, t, why))
    return sites


def movable_delay(w):
    """Can this word run in the return jump's delay slot (one step later relative to the A history, after a
    jump special in program order)? Not if it reads the A history, uses the previous word's memOffs
    (imm50), carries ERAM address bits or is an ERAM access / jump."""
    if w == 0:
        return True
    ii, slot = (w >> 16) & 0xff, (w >> 8) & 0x1f
    if ii & 7:
        return False
    if ii & 0xe0 in (0xc0, 0xe0):
        if is_imm50(w) or slot in (0x0d, 0x0e, 0x0f, 0x10) or 0x1a <= slot <= 0x1d:
            return False
    return ii & 0x18 not in (0x08, 0x18)


def acc_of(w):
    """Accumulator an op writes: 'A' / 'B' / None."""
    if not w:
        return None
    ii = (w >> 16) & 0xff
    if ii & 0xe0 == 0x80:
        return 'B' if w & 0x10 else 'A'
    if ii & 0xe0 in (0xc0, 0xe0):
        return 'B' if ii & 0x20 else 'A'
    return 'B' if ii & 0x40 else 'A'


def src_of(w):
    return {0x08: 'A', 0x10: 'B', 0x18: 'A'}.get((w >> 16) & 0x18) if w else None


def ring_writes(w):
    """memOffs this word writes to the ring (store with a source, or the specials that write cells)."""
    if not w:
        return set()
    ii, rr = (w >> 16) & 0xff, (w >> 8) & 0xff
    if ii & 0xe0 in (0xc0, 0xe0):
        slot = rr & 0x1f
        if slot == 0x18:
            return {0x78}
        if 0x1a <= slot <= 0x1d:
            return {0x60 + slot}
        if slot == 0x1e:
            return {0x7e}
        return set()
    return {rr & 0x7f} if ii & 0x18 else set()


def replaces(w, x):
    """Does this word replace accumulator x without reading it?"""
    if not w or acc_of(w) != x:
        return False
    ii, rr, cc = (w >> 16) & 0xff, (w >> 8) & 0xff, w & 0xff
    if ii & 0xe0 == 0x80:
        return bool(cc & 0x08) and not cc & 0x40
    if ii & 0xe0 in (0xc0, 0xe0):
        slot = rr & 0x1f
        writes = slot in (0x18, 0x1e) or 0x1a <= slot <= 0x1d or (src_of(w) is None and slot == 0x10)
        return writes and bool(rr & 0x20)
    return bool(ii & 0x20) or ii & 0xe0 == 0xa0


def reads(w, x):
    """Does this word read accumulator x as the running value (accumulate) or its history (source)?"""
    if not w:
        return False
    if src_of(w) == x:
        return True
    if acc_of(w) == x and not replaces(w, x):
        ii, rr, cc = (w >> 16) & 0xff, (w >> 8) & 0xff, w & 0xff
        if ii & 0xe0 in (0xc0, 0xe0):
            slot = rr & 0x1f
            if not (slot in (0x18, 0x1e) or 0x1a <= slot <= 0x1d or (src_of(w) is None and slot == 0x10)):
                return False
        elif ii & 0xe0 != 0x80 and cc == 0:
            return False                      # zero-coefficient accumulate: no write, no read
        return True
    return False


def dead_after(img, start, x):
    """Is accumulator x dead from slot 'start' on (sequential code)? The history reads (stores and jumps with
    source x) at start .. start+2 see the three instructions before them, i.e. the block's last words instead of
    the original ones, so none may be there -- even after a replace at 'start' (2026-10-04: Lo-Fi's R117 <- A right
    after the return, which a replace at the return had hidden)."""
    if any(src_of(img[pc]) == x for pc in range(start, min(start + 3, len(img)))):
        return False
    for pc in range(start, min(FRAMEWORK, len(img))):
        w = img[pc]
        if (w >> 16) & 0xe0 in (0xc0, 0xe0) and (w >> 8) & 0x1f in (0x0d, 0x0e, 0x0f) and pc != start:
            return False                      # a jump: stop analysing, be conservative
        if reads(w, x):
            return False
        if replaces(w, x):
            return True
    return True


def state_sites(img, skip=()):
    """Every blocker with its y cell, state cell and state store: (k, t, cell, q)."""
    out = []
    for k in range(6, FRAMEWORK - 6):
        a, b = img[k], img[k + 1]
        if k in skip or not (is_mac(a) and a & 0xff == 0xff and is_imm50(b) and b & 0xff == 0x80):
            continue
        x = acc_of(a)                       # the leak's accumulator (y itself may come from the other one)
        if src_of(a) is None:
            continue
        t = (a >> 8) & 0x7f
        s = None
        for j in range(k + 2, k + 5):
            w = img[j]
            if is_mac(w) and acc_of(w) == x and not replaces(w, x) and w & 0xff == 0x20 and (w >> 8) & 0x80 and src_of(w) is None:
                s = (w >> 8) & 0x7f
                break
        if s is None:
            w = img[k - 1]
            if is_mac(w) and acc_of(w) == x and replaces(w, x) and w & 0xff == 0x20 and (w >> 8) & 0x80:
                s = (w >> 8) & 0x7f
        if s is None:
            continue
        cell = (s - 1) & 0x7f
        for j in range(k + 2, k + 12):
            w = img[j]
            if is_mac(w) and src_of(w) == x and (w >> 8) & 0x7f == cell and w & 0xff == 0:
                out.append((k, t, cell, j))
                break
    return out


def find_post_sites(img, skip=(), protect=frozenset()):
    """Blockers fixed after their state store: (k, t, state cell, acc, J) or (k, reason)."""
    out = []
    for k in range(6, FRAMEWORK - 6):
        a, b = img[k], img[k + 1]
        if k in skip or not (is_mac(a) and a & 0xff == 0xff and is_imm50(b) and b & 0xff == 0x80):
            continue
        x = acc_of(a)
        if src_of(a) is None:
            out.append((k, 'y not stored'))
            continue
        t = (a >> 8) & 0x7f
        s = None
        for j in range(k + 2, k + 5):                       # template B: X += R[s] * 1.0
            w = img[j]
            if is_mac(w) and acc_of(w) == x and not replaces(w, x) and w & 0xff == 0x20 and (w >> 8) & 0x80 and src_of(w) is None:
                s = (w >> 8) & 0x7f
                break
        if s is None:                                       # template A: X = R[s] * 1.0 just before
            w = img[k - 1]
            if is_mac(w) and acc_of(w) == x and replaces(w, x) and w & 0xff == 0x20 and (w >> 8) & 0x80:
                s = (w >> 8) & 0x7f
        if s is None:
            out.append((k, 'no state read found'))
            continue
        cell = (s - 1) & 0x7f
        q = None
        for j in range(k + 2, k + 12):
            w = img[j]
            if is_mac(w) and src_of(w) == x and (w >> 8) & 0x7f == cell and w & 0xff == 0:
                q = j
                break
        if q is None:
            out.append((k, 'no state store found'))
            continue
        J = None
        for j in range(q - 1, min(q + 24, FRAMEWORK - 3)):
            # j = q - 1: the store itself runs in the jump's delay slot, before the block
            if j == q:
                continue
            # a free word to jump from; the return is j + 2 (even), or j + 3 when j + 2 is a free word too
            if img[j] == 0 and j not in protect and (j % 2 == 0 or img[j + 2] == 0):
                if any(t in ring_writes(img[i]) for i in range(k + 1, j + 2)) or \
                        any(cell in ring_writes(img[i]) for i in range(q + 1, j + 2)) or \
                        (j == q - 1 and k + 1 > q - 1):
                    break
                J = j
                break
        if J is None:
            out.append((k, 'no free even word after the store'))
            continue
        ret = J + 2 if J % 2 == 0 else J + 3
        # the block runs between the delay slot J + 1 and the return: the other accumulator's history read
        # right after the return must not have changed in the delay slot
        def other_ok(y):
            other = 'B' if y == 'A' else 'A'
            if acc_of(img[J + 1]) == other and writes_acc(img[J + 1]):
                return not any(src_of(img[i]) == other for i in range(ret, ret + 2))
            return True
        acc = next((y for y in ('A', 'B') if dead_after(img, ret, y) and other_ok(y)), None)
        if acc is None:
            out.append((k, 'no dead accumulator at the return'))
            continue
        out.append((k, t, cell, acc, J))
    return out


def touches(w, x):
    """Does an original word use accumulator x at all (writes it, reads it, or reads its history)? A
    zero-coefficient accumulate counts too: the firmware may write a parameter into its coefficient."""
    if not w:
        return False
    if src_of(w) == x:
        return True
    if acc_of(w) != x:
        return False
    ii, rr = (w >> 16) & 0xff, (w >> 8) & 0xff
    if ii & 0xe0 in (0xc0, 0xe0):
        slot = rr & 0x1f
        return slot in (0x18, 0x1e) or 0x1a <= slot <= 0x1d or (src_of(w) is None and slot == 0x10)
    return True


def writes_acc(w):
    if not w:
        return False
    ii, rr, cc = (w >> 16) & 0xff, (w >> 8) & 0xff, w & 0xff
    if ii & 0xe0 == 0x80:
        return True
    if ii & 0xe0 in (0xc0, 0xe0):
        slot = rr & 0x1f
        return slot in (0x18, 0x1e) or 0x1a <= slot <= 0x1d or (src_of(w) is None and slot == 0x10)
    return not (cc == 0 and not (ii & 0x20))


def is_jumpish(w):
    return bool(w) and (w >> 16) & 0xe0 in (0xc0, 0xe0) and (w >> 8) & 0x1f in (0x0d, 0x0e, 0x0f)


def jumps(img):
    """(jump special slot, destination) of every jump in a program image."""
    out = []
    for pc in range(1, FRAMEWORK):
        w = img[pc]
        if is_jumpish(w):
            out.append((pc, ((w & 0xff) << 1) - 0x80))
    return out


def y_copies(img, k, t):
    """Cells holding y's sign later in the sample: t itself, and copies made as Z = R[t] * c (c > 0, MAC
    replace) and stored from Z's history. With the floor shift, c * y keeps y's sign (negative stays <= -1)."""
    out = [t]
    for j in range(k + 1, min(k + 24, FRAMEWORK)):
        w = img[j]
        if t in ring_writes(w):
            break
        if is_mac(w) and replaces(w, acc_of(w)) and (w >> 8) & 0x7f == t and 0 < (w & 0xff) < 0x80 and not (w >> 16) & 0xe0 == 0xa0:
            z = acc_of(w)
            for i in range(j + 3, min(j + 8, FRAMEWORK)):
                v = img[i]
                if src_of(v) == z and is_mac(v) and v & 0xff == 0 or (src_of(v) == z and is_mac(v)):
                    # z unchanged between j and i - 3, so the store reads Z = c * y
                    if all(not (acc_of(img[m]) == z and writes_acc(img[m])) for m in range(j + 1, i - 2)):
                        out.append((v >> 8) & 0x7f)
                    break
    return out


def inplace(img, k, t, cell, q0, taken, why=None, protect=frozenset()):
    for tt in y_copies(img, k, t):
        r = inplace1(img, k, tt, cell, q0, taken, protect)
        if r:
            return r
    return None


def inplace1(img, k, t, cell, q0, taken, protect=frozenset()):
    """Place the correction (if y = R[t] < 0: R[cell] += 2) in free words after the state store q0, among
    original words that leave the accumulator alone. Returns [(slot, word)] or None."""
    for x in ('B', 'A'):
        ab = 0x40 if x == 'B' else 0
        srcb = 0x10 if x == 'B' else 0x08
        limit = FRAMEWORK - 1                 # anywhere after the store, as long as y and the state survive
        free = [pc for pc in range(q0 + 1, limit) if img[pc] == 0 and pc not in taken and pc not in protect
                and not is_imm50(img[pc + 1])]
        for p0 in free:
            for p1 in [f for f in free if f >= p0 + 3 and (f + 3) % 2 == 0 and f + 2 in free]:
                ld_cell = [f for f in free if p0 < f < p1 and f >= p1 - 2]
                if p1 + 1 in free:
                    ld = p1 + 1
                elif ld_cell:
                    ld = ld_cell[0]
                else:
                    continue
                qs = [f for f in free if f >= p1 + 5]
                if not qs:
                    break
                q = qs[0]
                span = range(p0, q + 1)
                if any(touches(img[i], x) or is_jumpish(img[i]) for i in span if i not in (p0, p1, ld, p1 + 2, q)):
                    continue
                if any(p0 - 2 <= j <= q or p0 < d <= q + 1 for j, d in jumps(img) if j not in (p1,)):
                    continue
                # a taken skip removes one pipeline step: the three original words after it must not read
                # an accumulator history (it would be one instruction off)
                if any(src_of(img[i]) for i in range(p1 + 3, p1 + 6) if i not in (q,)):
                    continue
                if any(t in ring_writes(img[i]) for i in range(k + 1, p0 + 1)):
                    continue
                if any(cell in ring_writes(img[i]) for i in range(q0 + 1, q + 1) if i not in (q,)):
                    continue
                if not dead_after(img, q + 1, x):
                    continue
                if not (img[p1 + 3] == 0 or not touches(img[p1 + 3], x)):
                    continue
                return [(p0, ((0x20 | ab) << 16) | ((0x80 | t) << 8) | 0x20),
                        (p1, ((0xc0 | srcb) << 16) | (0x0e << 8) | ((p1 + 3 + 0x80) // 2)),
                        (ld, ((0x20 | ab) << 16) | ((0x80 | cell) << 8) | 0x20),
                        (p1 + 2, (ab << 16) | (0x01 << 8) | 2),
                        (q, ((srcb | ab) << 16) | (cell << 8))]
    return None


def post_block(items, at, ret):
    """items: [(t, cell)] corrected with accumulator x; returns the words (at even)."""
    t0, c0, x = items[0][0], items[0][1], items[0][2]
    ab = 0x40 if x == 'B' else 0
    srcb = 0x10 if x == 'B' else 0x08
    out = [0] * (6 * len(items) + 4)
    for i, (t, cell, _) in enumerate(items):
        b = 6 * i
        out[b] = ((0x20 | ab) << 16) | ((0x80 | t) << 8) | 0x20            # X = R[t] * 1.0  (y)
        out[b + 3] = ((0xc0 | srcb) << 16) | (0x0e << 8) | ((at + b + 6 + 0x80) // 2)   # jmp.nonneg X(y)
        out[b + 4] = ((0x20 | ab) << 16) | ((0x80 | cell) << 8) | 0x20     # X = R[cell] * 1.0 (delay)
        out[b + 5] = (ab << 16) | (0x01 << 8) | 2                           # X += 2
        out[b + 8] = ((srcb | ab) << 16) | (cell << 8)                      # R[cell] <- X
    out += [jmp('always', ret), 0]
    return out


def jmp(cond, dest, src_a=False):
    assert dest % 2 == 0 and 0 <= dest <= 0x17e
    slot = {'always': 0x0f, 'nonneg': 0x0e}[cond]
    return ((0xc0 | (0x08 if src_a else 0)) << 16) | (slot << 8) | ((dest + 0x80) // 2)


def block(words, k, s, t, at):
    return [words[k], words[k + 1],
            (0x20 << 16) | ((0x80 | t) << 8) | 0x20,           # A = R[t] * 1.0
            0,
            (0x08 << 16) | (((s - 1) & 0x7f) << 8),            # R[s-1] <- A
            jmp('nonneg', at + 8, src_a=True),
            (0x20 << 16) | ((0x80 | ((s - 1) & 0x7f)) << 8) | 0x20,   # A = R[s-1] * 1.0
            (0x00 << 16) | (0x01 << 8) | 0x02,                 # A += 2
            jmp('always', k + 2 + (k % 2)),
            words[k + 2] if k % 2 else 0]


def nudge(c, at, step=1):
    """Ten words at even slot 'at': R[c] += step if R[c] < 0 (see tools/custom/lsp_tailfix.py)."""
    return [(0x20 << 16) | ((0x80 | c) << 8) | 0x20, 0, 0,
            jmp('nonneg', at + 6, src_a=True), 0,
            (0x00 << 16) | (0x01 << 8) | step, 0, 0,
            (0x08 << 16) | (c << 8), 0]


def nudge_run(cells, at):
    """R[c] += 1 if R[c] < 0 for each cell, six words a cell: the next cell's load may come before the
    previous cell's store, which reads the accumulator three instructions back. 'at' even."""
    out = [0] * (6 * len(cells) + 4)
    for i, c in enumerate(cells):
        b = 6 * i
        out[b] = (0x20 << 16) | ((0x80 | c) << 8) | 0x20               # A = R[c] * 1.0
        out[b + 3] = jmp('nonneg', at + b + 6, src_a=True)
        out[b + 5] = (0x00 << 16) | (0x01 << 8) | 1                     # A += 1
        out[b + 8] = (0x08 << 16) | (c << 8)                            # R[c] <- A
    return out


def patch(words, nudges=(), post=True, inline=True, tail=True, protect=frozenset()):
    """words: the program as the ROM holds it (loaded at slot 0x0a). nudges: state cells (memOffs) to nudge
    toward zero at the end of the program. post: fix the blockers the inline block cannot take after their
    state store. Returns (new words, sites fixed, all sites); new words is None when it does not fit."""
    img = [0] * BASE + list(words) + [0] * (LAST + 1 - BASE - len(words))
    sites = find_sites(img, protect)
    used = [x for x in sites if x[3] is None] if inline else []
    posts = []
    if post:
        done = {k for k, _, _, _ in used}
        posts = [p for p in find_post_sites(img, skip=done, protect=protect) if len(p) == 5]
    # in place first (no tail needed); the remaining posts use tail blocks
    inpl, taken = [], set()
    if post:
        for p in find_post_sites(img, skip={k for k, _, _, _ in used}):
            if len(p) != 2 and p[0] in [x[0] for x in posts]:
                pass
        for k, t, cell, q0 in state_sites(img, skip={k for k, _, _, _ in used}):
            pl = inplace(img, k, t, cell, q0, taken, protect=protect)
            if pl:
                inpl.append((k, t, pl))
                taken |= {sl for sl, _ in pl}
                taken |= {sl + 1 for sl, _ in pl}
                for sl, word in pl:              # the next placement must see these words (spans may not overlap)
                    img[sl] = word
        done_in = {k for k, _, _ in inpl}
        posts = [p for p in posts if p[0] not in done_in] if tail else []
        for k, t, pl in inpl:
            for sl, word in pl:
                img[sl] = word
    groups = {}
    for k, t, cell, acc, J in posts:
        groups.setdefault((J, acc), []).append((t, cell, acc))
    at = max([BASE + len(words)] + [sl + 1 for _, _, pl in inpl for sl, _ in pl])   # after in-place words in the tail
    at += at % 2
    nlen = (6 * len(nudges) + 4) if nudges else 0
    blen = sum(6 * len(v) + 6 for v in groups.values())
    need = nlen + ((2 + 10 * len(used) + blen) if (used or groups) else 0)
    if at + need > LAST + 1:
        if inline:
            return patch(words, nudges, post, inline=False, protect=protect)
        if tail:
            return patch(words, (), post, inline=False, tail=False, protect=protect)   # in-place fixes only
        return None, used, sites
    if nudges:
        img[at:at + nlen] = nudge_run(nudges, at)
        at += nlen
    if used or groups:
        img[at] = jmp('always', FRAMEWORK)
        at += 2
        for k, s_, t, _ in used:
            img[k - 2] = jmp('always', at)
            img[at:at + 10] = block(img, k, s_, t, at)
            at += 10
        for (J, acc), items in sorted(groups.items()):
            blk = post_block(items, at, J + 2 if J % 2 == 0 else J + 3)
            img[J] = jmp('always', at)
            img[at:at + len(blk)] = blk
            at += len(blk)
    fixed = used + [(k, None, t, None) for k, t, cell, acc, J in posts] + [(k, None, t, None) for k, t, _ in inpl]
    if not used and not groups and not nudges:
        last = max([BASE + len(words)] + [sl + 1 for _, _, pl in inpl for sl, _ in pl])
        return img[BASE:last], fixed, sites
    return img[BASE:at], fixed, sites


def full(prog_words, fw):
    head, tail = fw
    img = list(head) + list(prog_words) + [0] * (FRAMEWORK - BASE - len(prog_words)) + list(tail)
    return img + [0] * (384 - len(img))


def check_one(item):
    from lspfast import Fast
    import numpy as np
    n, name, w = item
    fw = framework()
    new, used, sites = patch(w, protect=protected(n))
    allk = sorted({k for k, *_ in sites} | {p[0] for p in find_post_sites([0] * BASE + w + [0] * (LAST + 1 - BASE - len(w)))})
    if not allk:
        return None
    if new is None:
        return f'{n:2d} {name:14s} no room ({len(w)} words)', False
    r = np.random.RandomState(1)
    noise = (r.randn(16000) * 600000).astype(np.int32)
    a, b = Fast(full(w, fw)), Fast(full(new, fw))
    oa, _ = a.run(len(noise), noise, noise)
    ob, _ = b.run(len(noise), noise, noise)
    da = int(np.abs(oa.astype(np.int64) - ob).max())
    ia = a.run(64000)[0][-1]
    ib = b.run(64000)[0][-1]
    ok = 0 <= ib < 256
    return (f'{n:2d} {name:14s} fixed {len(used)}/{len(allk)}  noise: max diff {da / 256:.2f} XP LSB  idle out {ia} -> {ib} {"ok" if ok else "NOT ZERO"}'), ok


def check():
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor(10) as ex:
        res = [r for r in ex.map(check_one, programs()) if r]
    for line, _ in res:
        print(line, flush=True)
    print(f'{sum(ok for _, ok in res)} of {len(res)} programs idle at zero after the patch')


if __name__ == '__main__':
    check()

# --- blocks that behave the same whether a taken jump runs one or two instructions after it ------------------------
# The stock programs never depend on the difference: the word right after a jump is 0 or wanted either way, and the
# word after that is overwritten at the destination. Build 0005 / 0016's blocks did depend on it (the "+2" sat two
# words after the conditional jump, so it always ran; a block's first word sat two words after the tail's jump to the
# framework, so it ran every sample), and the Overdrive types rang on the hardware (-21 dB) while the emulator, which
# runs one delay slot, showed nothing. Rules here: the second word after every jump is 0; the entry jump sits in the
# free word k+2 AFTER the blocker, so k, k+1 run in place; the block stores the state (same value either way), then
# corrects it after the store.
#   X0  R[s-1] <- A (s+L)      X1  A = R[t] * 1.0 (y)     X2  0            X3  0
#   X4  jmp.nonneg A -> X8     X5  A = R[s-1] * 1.0       X6  0            X7  A += 2
#   X8  0                      X9  0                      X10 R[s-1] <- A  X11 jmp -> k+5 (or k+5's word, jmp -> k+6)
#   X12 0                      X13 0                      (X14 0  X15 0 for the odd case)

def find_sites2(words, protect=frozenset()):
    """Template-A blockers usable with the post-store block: (k, s, t, j, reason or None), j = the free word that
    takes the entry jump (k+2 .. k+13; the word two after it must be 0 or the state store k+4, so that a second delay
    slot runs nothing new)."""
    sites = []
    for k in range(6, len(words) - 18):
        a, b = words[k], words[k + 1]
        if not (is_mac(a) and a & 0xff == 0xff and is_imm50(b) and b & 0xff == 0x80):
            continue
        t = (a >> 8) & 0x7f
        ld = words[k - 1]
        s = (ld >> 8) & 0x7f
        cell = (s - 1) & 0x7f
        why, j = None, None
        st = words[k + 4]
        if not (is_mac(ld) and (ld >> 16) & 0x20 and (ld >> 16) & 0x18 == 0 and ld & 0xff == 0x20 and ld & 0x8000):
            why = 'k-1 is not A = R[s] * 1.0'
        elif (a >> 16) & 0x18 != 0x08 or (a >> 16) & 0x40:
            why = 'k does not store A'
        elif not (is_mac(st) and (st >> 16) & 0x18 == 0x08 and (st >> 8) & 0x7f == cell and st & 0xff == 0):
            why = 'no state store at k+4'
        else:
            reasons = []
            for jj in range(k + 2, k + 14):
                r = jj + 3 + ((jj + 3) % 2)              # return target (even); for odd jj+3 its word is copied
                if words[jj] != 0 or (words[jj + 2] != 0 and jj + 2 != k + 4):   # k+4 (the state store) may run as a second delay slot: same value
                    reasons.append(f'{jj - k}:not free'); continue
                if any(x in protect for x in range(jj, r + 1)):
                    reasons.append(f'{jj - k}:protected'); continue
                if any(is_jumpish(words[x]) for x in range(jj + 1, r + 1)):
                    reasons.append(f'{jj - k}:jump'); continue
                if jj > k + 2 and any(t in ring_writes(words[x]) or cell in ring_writes(words[x]) for x in range(k + 5, jj + 2) if x != k + 4):
                    reasons.append(f'{jj - k}:t/cell rewritten'); continue
                if jj + 1 <= k + 3 and src_of(words[jj + 1]) == 'A' and jj + 1 >= k + 2:
                    pass
                if not dead_after(words, r, 'A'):
                    reasons.append(f'{jj - k}:A read after'); continue
                if (jj + 3) % 2 and ((words[jj + 3] >> 16) & 7 or src_of(words[jj + 3]) == 'A'):
                    reasons.append(f'{jj - k}:copied word unsafe'); continue
                j = jj
                break
            if j is None:
                why = 'no entry: ' + ' '.join(reasons)
        sites.append((k, s, t, j, why))
    return sites


def jmp_stock(cond, dest):
    """Jump words exactly as the stock programs encode them (59 / 31 cases): jmp.nonneg = 0xc86e.., jmp always = 0xc86f..
    (Builds 0005 / 0016 used 0xc00f.. for the unconditional jump, a form no stock program has.)"""
    assert dest % 2 == 0 and 0 <= dest <= 0x17e
    return (0xc86e00 if cond == 'nonneg' else 0xc86f00) | ((dest + 0x80) // 2)


def block2(words, k, s, t, j, at):
    """The block for a site entered from the free word j. Every word is an encoding the stock programs use; the
    second word after each jump is 0 (or the state store), so one or two delay slots give the same result.
      X0  R[s-1] <- A   (only for j = k+2: with one delay slot the original store k+4 is skipped; the same value)
      X1  A = R[t] * 1.0 (y)   X2 0   X3 0   X4 jmp.nonneg A -> X12   X5 0   X6 0
      X7  A = 2 (0x200102)     X8 A += R[s-1] * 1.0     X9 0   X10 0   X11 R[s-1] <- A
      X12 jmp -> r   X13 0   X14 0        (odd r: X12 = r's word, X13 jmp -> r+1, X14 0, X15 0)"""
    cell = (s - 1) & 0x7f
    out = [(0x08 << 16) | (cell << 8) if j == k + 2 else 0,            # X0
           (0x20 << 16) | ((0x80 | t) << 8) | 0x20,                     # X1
           0, 0,
           jmp_stock('nonneg', at + 12),                                # X4
           0, 0,
           0x200102,                                                    # X7  A = 2
           (0x00 << 16) | ((0x80 | cell) << 8) | 0x20,                  # X8  A += R[s-1] * 1.0
           0, 0,
           (0x08 << 16) | (cell << 8)]                                  # X11 R[s-1] <- A
    r = j + 3
    if r % 2 == 0:
        out += [jmp_stock('always', r), 0, 0]
    else:
        out += [words[r], jmp_stock('always', r + 1), 0, 0]
    return out


def patch2(words, protect=frozenset()):
    """Returns (new words or None, sites fixed, all sites)."""
    img = [0] * BASE + list(words) + [0] * (LAST + 1 - BASE - len(words))
    sites = find_sites2(img, protect)
    used = [x for x in sites if x[4] is None]
    at = BASE + len(words)
    at += at % 2

    def need(u):
        return 4 + sum(len(block2(img, k, s_, t, j, 0)) + len(block2(img, k, s_, t, j, 0)) % 2 for k, s_, t, j, _ in u)
    while used and at + need(used) > LAST + 1:      # drop the last sites until the tail holds the blocks
        used = used[:-1]
    if not used:
        return None, used, sites
    img[at] = jmp_stock('always', FRAMEWORK)
    img[at + 1] = img[at + 2] = img[at + 3] = 0
    at += 4
    for k, s_, t, j, _ in used:
        blk = block2(img, k, s_, t, j, at)
        img[j] = jmp_stock('always', at)
        img[at:at + len(blk)] = blk
        at += len(blk) + len(blk) % 2
    assert at <= LAST + 1
    return img[BASE:LAST + 1], used, sites


# --- entry anywhere after the state store (every blocker shape, tools/custom/lsp_blockfix.py 2026-10-04) ------------------

def y_cells(img, k, t):
    """(cell, slot of its store) for every cell that holds y's sign later in the sample: t itself (slot k) and copies
    Z = R[t] * c (0 < c < 1, MAC replace) stored from Z's history (y_copies with the store slot)."""
    out = [(t, k)]
    for j in range(k + 1, min(k + 24, FRAMEWORK)):
        w = img[j]
        if t in ring_writes(w):
            break
        if is_mac(w) and replaces(w, acc_of(w)) and (w >> 8) & 0x7f == t and 0 < (w & 0xff) < 0x80 and not (w >> 16) & 0xe0 == 0xa0:
            z = acc_of(w)
            for i in range(j + 3, min(j + 8, FRAMEWORK)):
                v = img[i]
                if src_of(v) == z and is_mac(v):
                    if all(not (acc_of(img[m]) == z and writes_acc(img[m])) for m in range(j + 1, i - 2)):
                        out.append(((v >> 8) & 0x7f, i))
                    break
    return out


def ctrl(w):
    """The bits an instruction contributes to an ERAM address when it runs inside a transfer's window."""
    return (w >> 16) & 7


def eram_accesses(words):
    L = Lsp(list(words) + [0] * max(0, 0x180 - len(words)))
    return [pc for pc, o in enumerate(L.ins) if o.eread or o.ewrite]


def jump_dest(w):
    return (w & 0xff) * 2 - 0x80


def exec_order(img, start, stop, two_delay, taken, limit=600):
    """Slots executed from 'start' until one >= stop (jumps followed; a conditional jump goes the 'taken' way)."""
    seq, pc, pending = [], start, None
    while not (stop <= pc < FRAMEWORK) and len(seq) < limit:        # a block in the tail (>= FRAMEWORK) is followed
        seq.append(pc)
        w = img[pc]
        nxt = pc + 1
        if pending is not None:
            dest, n = pending
            n -= 1
            pending = (dest, n) if n else None
            if n == 0:
                nxt = dest
        elif is_jumpish(w) and ((w >> 8) & 0x1f == 0x0f or taken):
            pending = (jump_dest(w), 2 if two_delay else 1)
        pc = nxt
    return seq


def eram_params(seq_words, idx):
    """(tap, base) of an ERAM transfer, as Lsp._eram computes them, for the transfer at index idx of a word list
    (the words before it in executed order)."""
    o = decode(seq_words[idx] & 0xffffff)
    rd, wr = S_RD0 <= o.slot <= S_RD0 + 3, o.slot == S_WLATCH
    start = idx - (8 if wr else 12)
    if start < 0:
        return None

    def wstart(i):
        q = decode(seq_words[i] & 0xffffff)
        return q.op == 'sp' and q.src is None and q.slot == S_WLATCH and ctrl(seq_words[i]) != 0
    if wr and start >= 1 and not wstart(start) and wstart(start - 1):
        start -= 1
    c = lambda i: ctrl(seq_words[start + i])
    tap = (c(0) & 6) == 4
    base = 0
    for i in range(1, 7):
        incr = (c(i) << ((i - 1) * 3)) & 0xffff
        if tap:
            incr = 1 if (c(i) == 2 and i == 1) else 0
        if i < 6 or c(i) & 1:
            base += incr
    return tap, base & 0xffff


def fit_windows(stock, new, lo, hi, accesses, own, cases=((False, False), (False, True), (True, False), (True, True))):
    """Make the ERAM transfers at slots lo .. hi see, in the executed order of the new program, the control bits the
    stock program gives them statically (the LSP builds ERAM addresses from the control bits of the 13 instructions
    it actually executed before a transfer: Build 0005). The fix's own words ('own': slots whose bits 16-18 are free
    to set, i.e. everything but its jumps) take the bits of the stock words they displace; a displaced original
    word must already match. cases: (two delay slots, correction taken). Returns {slot: ctrl} to apply, or None."""
    acc = [p for p in accesses if lo <= p <= hi]
    if not acc:
        return {}
    req = {}
    for two, taken in cases:
        seq = exec_order(new, lo - 16, hi + 1, two, taken)
        for p in acc:
            if p not in seq:
                return None
            i = seq.index(p)
            if i < 13:
                return None
            for d in range(1, 14):
                x, want = seq[i - d], ctrl(stock[p - d])
                if x in own:
                    if req.get(x, want) != want:
                        return None
                    req[x] = want
                elif ctrl(new[x]) != want:
                    return None
    trial = list(new)
    for x, v in req.items():
        trial[x] = (trial[x] & ~0x070000) | (v << 16)
    for two, taken in cases:                      # the full address rule, including the write-start adjustment
        seq = exec_order(trial, lo - 16, hi + 1, two, taken)
        for p in acc:
            i = seq.index(p)
            ex = [trial[x] for x in seq[:i + 1]]
            if eram_params(ex, i) != eram_params(stock, p):
                return None
    return req


def windows_ok(stock, new, lo, hi, accesses):
    return fit_windows(stock, new, lo, hi, accesses, set()) is not None


def ring_reads(words):
    """memOffs the program reads from the ring (any MAC with a coefficient, imm50's previous cell, specials)."""
    out = set()
    L = Lsp(list(words) + [0] * max(0, 0x180 - len(words)))
    for pc, o in enumerate(L.ins):
        w = words[pc] if pc < len(words) else 0
        if not w:
            continue
        if o.op == 'mac' and o.cc != 0:
            out.add(o.mem)
        elif o.op == 'sp':
            out.add(o.mem)
            if o.imm50:
                out.add(o.prevMem)
    return out


def scratch_cells(words, params=frozenset()):
    """Ring cells a block may use as scratch: never read by the program this sample, and ageing (memOffs + 1 per
    sample) into cells that are written before they are read again. Parameter slots are taken as read + written."""
    words = analysis_view(words, params)
    reads, writes = ring_reads(words), set()
    for pc, w in enumerate(words):
        writes |= ring_writes(w)
        if pc in params:
            reads.add((w >> 8) & 0x7f); writes.add((w >> 8) & 0x7f)
    out = []
    for f in range(0x08, 0x70):                   # 1-4 encode immediates, 0 / 5-7 and 0x70+ are the I/O and junction cells
        ok = f not in reads and f not in writes
        m = f
        while ok:
            m = (m + 1) & 0x7f
            if m in writes:
                break                         # overwritten before anyone reads the aged scratch value
            if m in reads or m == f:
                ok = False
        if ok:
            out.append(f)
    return out


def analysis_view(words, params):
    """The program as the liveness / ring analysis must see it: a parameter slot's coefficient byte is whatever the
    firmware writes (the ROM often holds 0 there, which reads as an inert word), so give it a nonzero coefficient.
    Bits 8-23 (op class, cell, control bits) are what the ROM holds: the firmware only writes the coefficient."""
    out = list(words)
    for x in params:
        if x < len(out) and out[x] and out[x] & 0xff == 0:
            out[x] |= 0x7f
    return out


def find_sites3(words, params=frozenset(), windows=None, scratch=(), end=None):
    """Every blocker (state_sites: k, y cell t, state cell, state store q) with the free word j that takes the entry
    jump and the cell y is read from: (k, t, cell, q, j, yc, reason or None, extra). The block runs after the store
    q (q in the delay slot, or re-done as X0 when q is the second word after j), reads R[yc] (y or a positive
    multiple of it) and R[cell] and conditionally rewrites R[cell]; so j may be anywhere up to the next rewrite of
    R[yc] / R[cell]. Needs: words j and j+2 free (j+2 may be q), j and a copied word not parameter slots, no jump
    or ERAM transfer near, the ERAM transfers after the return seeing the same control bits (fit_windows), no read
    of R[cell] after q, no imm50 whose previous word changes, and A dead at the return r (= j+3, or j+4 with j+3
    copied into the block) -- or, with a scratch cell, A saved at the entry and restored before the return.
    extra = {'save': scratch cell or None, 'ctrl': {block index: control bits}}."""
    out = []
    rom = words
    words = analysis_view(rom, params)
    accesses = eram_accesses(words)
    jlist = jumps(words)
    scratch = list(scratch)
    claimed = set()                          # entry words (j .. j + 4) already given to an earlier blocker (round 84:
    claimed_j = {}                           # Tremolo's two blockers both took j = 25, the second jump replacing the first);
    for k, t, cell, q in state_sites(words):  # the same j again is allowed: patch3 merges such blockers into one block
        reasons, found = [], None
        for yc, yat in y_cells(words, k, t):
            if yat in params:
                continue                         # a copy scaled by a parameter: its sign is not y's for sure
            for jj in range(max(k + 2, yat - 1), min(end or len(words), FRAMEWORK - 6)):
                r = jj + 3 + ((jj + 3) % 2)
                if words[jj] != 0 or (words[jj + 2] != 0 and jj + 2 != q):
                    continue
                if jj not in claimed_j and claimed & set(range(jj, jj + 5)):
                    reasons.append(f'{jj - k}:entry overlaps'); continue
                if jj in claimed_j and (claimed_j[jj] or not dead_after(words, jj + 3 + ((jj + 3) % 2), 'A')):
                    reasons.append(f'{jj - k}:shared entry needs A dead'); continue
                if jj + 3 <= q:
                    reasons.append(f'{jj - k}:before the store'); continue
                if jj in params or (r == jj + 4 and jj + 3 in params):
                    reasons.append(f'{jj - k}:parameter slot'); continue
                if any(jj - 16 <= a <= r + 15 or jj - 16 <= d <= r + 15 for a, d in jlist):
                    reasons.append(f'{jj - k}:jump near'); continue
                if any(jj + 1 <= p <= r - 1 for p in accesses):
                    reasons.append(f'{jj - k}:ERAM transfer inside'); continue
                if any((yc in ring_writes(words[x]) and x != yat or cell in ring_writes(words[x]) and x != q) for x in range(k + 1, jj + 3)):
                    reasons.append(f'{jj - k}:y/cell rewritten'); break
                if any(is_mac(words[x]) and (words[x] >> 8) & 0x7f == cell and words[x] & 0xff for x in range(q + 1, jj + 3)):
                    reasons.append(f'{jj - k}:cell read'); break
                if is_imm50(words[jj + 1]) or is_imm50(words[r]) or (r == jj + 4 and is_imm50(words[r - 1])):
                    reasons.append(f'{jj - k}:imm50'); continue
                if r == jj + 4 and (src_of(words[jj + 3]) == 'A' or writes_acc(words[jj + 3]) and acc_of(words[jj + 3]) == 'A'):
                    reasons.append(f'{jj - k}:copied word uses A'); continue
                save = None
                if not dead_after(words, r, 'A'):
                    # save / restore: the words after the return then see A as after j+1; only the history read at
                    # r itself (the value after j) could differ, when j+1 writes A
                    if not scratch or (writes_acc(words[jj + 1]) and acc_of(words[jj + 1]) == 'A' and src_of(words[r]) == 'A'):
                        reasons.append(f'{jj - k}:A read after'); continue
                    save = scratch[0]
                trial = list(rom) + [0] * max(0, 0x1a0 - len(rom))
                blk = block3(trial, yc, cell, q, jj, FRAMEWORK, save)
                trial[jj] = jmp_stock('always', FRAMEWORK)
                trial[FRAMEWORK:FRAMEWORK + len(blk)] = blk
                own = {FRAMEWORK + i for i, w in enumerate(blk) if not is_jumpish(w)}
                req = fit_windows(rom, trial, jj, r + 14, accesses, own)
                if req is None:
                    reasons.append(f'{jj - k}:ERAM window'); continue
                found = (jj, yc, {'save': save, 'ctrl': {x - FRAMEWORK: v for x, v in req.items()}})
                break
            if found:
                break
        if found:
            claimed |= set(range(found[0], found[0] + 5))
            claimed_j[found[0]] = found[2]['save'] is not None
            if found[2]['save'] is not None:
                scratch.pop(0)
            out.append((k, t, cell, q, found[0], found[1], None, found[2]))
        else:
            out.append((k, t, cell, q, None, None, 'no entry: ' + ' '.join(reasons[-6:]), {}))
    return out


def block3(words, yc, cell, q, j, at, save=None, ctrl_bits=None):
    """block2 for a (yc, cell, q, j) site: X0 re-does the state store only when q is the second word after j. With
    'save' (a scratch cell), X2 saves A's history (the value A has after j+2) and X12 restores it before the return
    jump, so the words after the return see A as before. ctrl_bits: {index: bits 16-18} from fit_windows."""
    out = [(0x08 << 16) | (cell << 8) if j + 2 == q else 0,
           (0x20 << 16) | ((0x80 | yc) << 8) | 0x20,
           (0x08 << 16) | (save << 8) if save is not None else 0,
           0,
           jmp_stock('nonneg', at + 12),
           0, 0,
           0x200102,
           (0x00 << 16) | ((0x80 | cell) << 8) | 0x20,
           0, 0,
           (0x08 << 16) | (cell << 8)]
    r = j + 3
    if save is not None:
        out.append((0x20 << 16) | ((0x80 | save) << 8) | 0x20)
    if r % 2 == 0:
        out += [jmp_stock('always', r), 0, 0]
    else:
        out += [words[r], jmp_stock('always', r + 1), 0, 0]
    for i, v in (ctrl_bits or {}).items():
        out[i] = (out[i] & ~0x070000) | (v << 16)
    return out


def block3m(words, items, j, at, ctrl_bits=None):
    """block3 for several blockers sharing the entry j (items: [(yc, cell, q, save)]): their bodies one after another,
    then one return."""
    out = []
    for yc, cell, q, save in items:
        b = block3(words, yc, cell, q, j, at + len(out), save)
        body = 12 + (1 if save is not None else 0)
        if out and b[0]:
            b[0] = 0                         # only the first body may re-do a store
        out += b[:body]
    tail = block3(words, items[-1][0], items[-1][1], items[-1][2], j, at + len(out) - 12 - (1 if items[-1][3] is not None else 0),
                  items[-1][3])
    out += tail[12 + (1 if items[-1][3] is not None else 0):]
    for i, v in (ctrl_bits or {}).items():
        out[i] = (out[i] & ~0x070000) | (v << 16)
    return out


BLOCK = 18          # the longest block (15 .. 17 words, kept even)


def inplace3(words, k, t, cell, q, taken, params=frozenset(), accesses=None):
    """The correction in free words of the program itself, for programs without a free tail:
         p0  A = R[yc] * 1.0 (y)   p0+1  A = 2   p0+2  A += R[cell] * 1.0   p1 = p0+3  jmp.nonneg A(y) -> p1+4
         p1+1, p1+2  original words (delay slots; zero or not touching A)   p1+3  R[cell] <- A   p1+4 (even) ...
    With one or two delay slots the same words run; a taken jump skips only the store (and the second delay slot,
    a word that does not touch A). Needs A dead from p1+4 (its history reads at p1+4 .. p1+6 would see the
    correction). Returns [(slot, word)] or None."""
    rom = words
    words = analysis_view(rom, params)
    accesses = eram_accesses(words) if accesses is None else accesses
    jlist = jumps(words)
    for yc, yat in y_cells(words, k, t):
        if yat in params:
            continue
        lo = max(q + 1, yat + 1)
        for p0 in range(lo, FRAMEWORK - 8):
            p1 = p0 + 3
            if (p1 + 4) % 2:
                continue
            slots = (p0, p0 + 1, p0 + 2, p1, p1 + 3)
            if any(words[x] != 0 or x in taken or x in params for x in slots):
                continue
            mid = (p1 + 1, p1 + 2)
            if any(touches(words[x], 'A') or is_jumpish(words[x]) or is_imm50(words[x]) or x in taken for x in mid):
                continue
            if any(is_imm50(words[x]) for x in (p0 + 1, p0 + 2, p1 + 1, p1 + 4)):
                continue                         # a word whose previous word changes
            if any(p0 - 16 <= a <= p1 + 19 or p0 - 16 <= d <= p1 + 19 for a, d in jlist):
                continue
            if any(p0 <= p <= p1 + 3 for p in accesses):
                continue
            if any((yc in ring_writes(words[x]) and x != yat or cell in ring_writes(words[x]) and x != q) for x in range(k + 1, p1 + 4)):
                break
            if any(is_mac(words[x]) and (words[x] >> 8) & 0x7f == cell and words[x] & 0xff for x in range(q + 1, p1 + 4)):
                break
            if not dead_after(words, p1 + 4, 'A'):
                continue
            pl = [(p0, (0x20 << 16) | ((0x80 | yc) << 8) | 0x20),
                  (p0 + 1, 0x200102),
                  (p0 + 2, (0x00 << 16) | ((0x80 | cell) << 8) | 0x20),
                  (p1, jmp_stock('nonneg', p1 + 4)),
                  (p1 + 3, (0x08 << 16) | (cell << 8))]
            trial = list(rom)
            for sl, w in pl:
                trial[sl] = w
            req = fit_windows(rom, trial, p0, p1 + 18, accesses, {p0, p0 + 1, p0 + 2, p1 + 3})
            if req is None:
                continue
            return [(sl, (w & ~0x070000) | (req.get(sl, 0) << 16)) for sl, w in pl]
    return None


def block4(words, k, t, cell, at, f, ctrl_bits=None):
    """The two-delay-slot block entered from the free word k-2 (the hardware's jump: k-1 and k run as delay slots,
    so the block starts with the imm50 of k+1):
      X0  jmp.nonneg A (history = y, from k-3) -> X8     X1  A += R[t] * 0 (gives X2 its previous cell t)
      X2  copy of k+1 (imm50: A = s + L(y))              X3  A = 2        X4  0
      X5  R[f] <- A (scratch: the history of X2, s + L(y))                X6  A += R[f] * 1.0      X7  0
      X8  jmp -> k+2 (odd k+2: X8 = copy of k+2, X9 jmp -> k+3)   then two zero words
    k+4 (or the store up to k+6) then stores the history two words after the return jump: X6, or X2 when taken."""
    out = [jmp_stock('nonneg', at + 8),
           (0x00 << 16) | ((0x80 | t) << 8),
           words[k + 1],
           0x200102,
           0,
           (0x08 << 16) | (f << 8),
           (0x00 << 16) | ((0x80 | f) << 8) | 0x20,
           0]
    if (k + 2) % 2 == 0:
        out += [jmp_stock('always', k + 2), 0, 0, 0]
    else:
        out += [words[k + 2], jmp_stock('always', k + 3), 0, 0]
    for i, v in (ctrl_bits or {}).items():
        out[i] = (out[i] & ~0x070000) | (v << 16)
    return out


BLOCK4 = 12


def find_sites4(words, params=frozenset(), skip=()):
    """Template-A blockers for block4: (k, t, cell, reason or None). k-2 free, k+2 .. q-1 leave A alone (q = the
    state store, k+4 .. k+6), A dead after it, no jump or ERAM transfer near, imm50 at k+1 (copied)."""
    out = []
    words = analysis_view(words, params)
    accesses = eram_accesses(words)
    jlist = jumps(words)
    for k, t, cell, q in state_sites(words):
        if k in skip:
            continue
        ld, a, b = words[k - 1], words[k], words[k + 1]
        why = None
        if not (k + 4 <= q <= k + 6):
            why = 'state store not at k+4 .. k+6'
        elif not (is_mac(ld) and replaces(ld, 'A') and ld & 0xff == 0x20 and (ld >> 8) & 0x7f == (cell + 1) & 0x7f):
            why = 'k-1 is not A = R[s] * 1.0'
        elif src_of(a) != 'A' or acc_of(a) != 'A' or not is_imm50(b) or acc_of(b) != 'A':
            why = 'k / k+1 not the A-form blocker'
        elif words[k - 2] != 0:
            why = 'k-2 not free'
        elif (k - 2) in params:
            why = 'k-2 a parameter slot'
        elif any(touches(words[x], 'A') or is_jumpish(words[x]) or is_imm50(words[x]) for x in range(k + 2, q)):
            why = 'k+2 .. q-1 use A'
        elif (k + 2) % 2 and ((k + 2) in params or is_imm50(words[k + 3])):
            why = 'k+2 cannot be copied'
        elif not dead_after(words, q + 1, 'A'):
            why = 'A read after the store'
        elif any(k - 18 <= s_ <= k + 20 or k - 18 <= d <= k + 20 for s_, d in jlist):
            why = 'jump near'
        elif any(k - 2 <= p <= q for p in accesses):
            why = 'ERAM transfer inside'
        out.append((k, t, cell, why))
    return out


def patch3(words, params=frozenset(), windows=None, protect=None, limit=None):
    """Returns (new words or None, sites fixed, all sites). Blocks go to the free tail: first the delay-slot-agnostic
    block3 (entry after the state store), then block4 (entry at k-2, two delay slots) for the blockers block3 cannot
    reach; blockers the tail cannot hold get the in-place correction (inplace3) when the program has the free words.
    limit: fix at most this many blockers (in that order)."""
    if protect is not None:                      # old callers: one set for both
        params = protect
    img = [0] * BASE + list(words) + [0] * (LAST + 1 - BASE - len(words))
    stock = list(img)
    view = analysis_view(img, params)
    scratch = scratch_cells(img, params)
    sites = find_sites3(img, params, scratch=scratch, end=BASE + len(words))
    accesses = eram_accesses(view)
    cand = [x for x in sites if x[6] is None]
    if limit is not None:                        # tools/dsp/lsp_validate.py: fewer blockers when the full set wobbles at idle
        cand = cand[:limit]
    at = BASE + len(words)
    at += at % 2
    room = LAST + 1 - at - 4
    used = []
    for site in cand:
        n = 12 + (1 if site[7]['save'] is not None else 0) if any(u[4] == site[4] for u in used) else \
            len(block3(img, site[5], site[2], site[3], site[4], 0, site[7]['save']))
        n += n % 2
        if n > room:
            break
        used.append(site)
        room -= n
    # blockers sharing an entry word: one merged block, checked against the ERAM windows as a whole
    groups = {}
    for site in used:
        groups.setdefault(site[4], []).append(site)
    for jj, grp in list(groups.items()):
        if len(grp) < 2:
            continue
        items = [(x[5], x[2], x[3], x[7]['save']) for x in grp]
        tat = at + 4                         # where the tail's blocks start (after the tail's own jump)
        trial = list(img) + [0] * 0x40
        blk = block3m(trial, items, jj, tat)
        trial[jj] = jmp_stock('always', tat)
        trial[tat:tat + len(blk)] = blk
        own = {tat + i for i, w in enumerate(blk) if not is_jumpish(w)}
        r = jj + 3 + ((jj + 3) % 2)
        req = fit_windows(img, trial, jj, r + 14, accesses, own)
        if req is None:
            used = [x for x in used if x not in grp[1:]]       # keep the first, drop the merge
            groups[jj] = grp[:1]
        else:
            groups[jj] = grp
            for x in grp:
                x[7]['ctrl_m'] = {i - tat: v for i, v in req.items()}
    taken = set()
    for site in used:
        j = site[4]
        taken |= {j, j + 1, j + 2, j + 3, j + 4}
    scratch = [f for f in scratch if f not in {x[7].get('save') for x in used}]
    # block4 for the rest (two delay slots)
    b4 = []
    for k, t, cell, why in find_sites4(img, params, skip={x[0] for x in used}):
        if why or room < BLOCK4 or not scratch or (k - 2) in taken or (limit is not None and len(used) + len(b4) >= limit):
            continue
        f = scratch[0]
        trial = list(stock) + [0] * 0x20
        trial[k - 2] = jmp_stock('always', FRAMEWORK)
        blk = block4(trial, k, t, cell, FRAMEWORK, f)
        trial[FRAMEWORK:FRAMEWORK + BLOCK4] = blk
        own = {FRAMEWORK + i for i, w in enumerate(blk) if not is_jumpish(w)}
        req = fit_windows(stock, trial, k - 2, k + 18, accesses, own, cases=((True, False), (True, True)))
        if req is None:
            continue
        b4.append((k, t, cell, f, {x - FRAMEWORK: v for x, v in req.items()}))
        scratch = scratch[1:]
        room -= BLOCK4
        taken |= set(range(k - 2, k + 7))
    inpl = []
    done = {x[0] for x in used} | {x[0] for x in b4}
    for site in [x for x in sites if x[0] not in done]:
        if limit is not None and len(used) + len(b4) + len(inpl) >= limit:
            break
        k, t, cell, q = site[:4]
        pl = inplace3(img, k, t, cell, q, taken, params, accesses)
        if pl:
            inpl.append((site, pl))
            taken |= {sl for sl, _ in pl} | {sl + 1 for sl, _ in pl}
            for sl, word in pl:
                img[sl] = word
    if not used and not b4 and not inpl:
        return None, [], sites
    if used or b4:
        img[at] = jmp_stock('always', FRAMEWORK)
        img[at + 1] = img[at + 2] = img[at + 3] = 0
        at += 4
        done_j = set()
        for k, t, cell, q, j, yc, _, extra in used:
            if j in done_j:
                continue
            grp = groups.get(j, [])
            if len(grp) > 1:
                blk = block3m(img, [(x[5], x[2], x[3], x[7]['save']) for x in grp], j, at, extra.get('ctrl_m'))
            else:
                blk = block3(img, yc, cell, q, j, at, extra['save'], extra['ctrl'])
            done_j.add(j)
            img[j] = jmp_stock('always', at)
            img[at:at + len(blk)] = blk
            at += len(blk) + len(blk) % 2
        for k, t, cell, f, cb in b4:
            img[k - 2] = jmp_stock('always', at)
            img[at:at + BLOCK4] = block4(img, k, t, cell, at, f, cb)
            at += BLOCK4
        assert at <= LAST + 1
    fixed = used + [(k, t, cell, k + 4, k - 2, f, 'block4', cb) for k, t, cell, f, cb in b4] + \
        [(k, t, cell, q, pl[0][0], (pl[0][1] >> 8) & 0x7f, 'inplace', {}) for (k, t, cell, q, _, _, _, _), pl in inpl]
    end = max(at, max([sl + 1 for _, pl in inpl for sl, _ in pl] + [BASE + len(words)]))
    return img[BASE:end], fixed, sites


def hand60(words):
    """Rhodes Multi (program 60, round 85): the stock final DC blockers (L state ring[4c] -> [4b], y ring[7f]; R ring[4e] ->
    [4d], y ring[7e], slots 0x119-0x127) sit in the dead band and the auto pan after them sweeps that DC across L / R.
    There are no free 12-word windows, so the output copy at the end (0x162-0x168: ring[77] <- R out, ring[79] <- L out,
    zero-coefficient words) is folded into two stores in free words, and the correction goes to 0x163-0x16f: the stock
    code has already stored the state s, so only when y < 0 is s + 2 stored over it. The sign of y is that of the auto
    pan's output (gain >= 0): A holds L out, B holds R out (B is never written). Stock forms only (jmp.nonneg A 0xc86e,
    jmp.nonneg B 0xd06e, A = 2, A += R[x] * 1.0, R[x] <- A).
    The hardware's rules (round 85, read back with tools/firmware/sc8850_lspdump.py): a conditional jump has one delay
    slot (the word after the jump word), and the jump word itself writes A (A = src * its destination byte), so nothing
    after a jump may rely on A from before it. The same result under two delay slots (the extra word only adds to A on a
    path whose store is skipped):
        160  R[79] <- A (L out)       162  R[77] <- B (R out)
        163  jmp.nonneg A (L out) -> 16a      164  A = 2 (delay slot)
        165  A += R[4b]   166  -   167  -     168  R[4b] <- A (s + 2, not taken: y < 0)   169  -
        16a  jmp.nonneg B (R out) -> 170      16b  A = 2 (delay slot)
        16c  A += R[4d]   16d  -   16e  -     16f  R[4d] <- A (s + 2)                     170  framework"""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x168 and img[0x160] == 0 and img[0x167] == 0
    assert img[0x162:0x169] == [0x20fe00, 0x00ca20, 0x20ff00, 0x00c920, 0x087700, 0, 0x087900]
    patch = {0x160: 0x087900, 0x162: 0x107700,
             0x163: jmp_stock('nonneg', 0x16a), 0x164: 0x200102, 0x165: 0x00cb20, 0x166: 0, 0x167: 0, 0x168: 0x084b00,
             0x169: 0, 0x16a: 0xd06e00 | (FRAMEWORK + 0x80) // 2, 0x16b: 0x200102, 0x16c: 0x00cd20, 0x16d: 0, 0x16e: 0,
             0x16f: 0x084d00}
    for sl, w in patch.items():
        img[sl] = w
    return img[BASE:LAST + 1]


def hand57(words):
    """Cl.Gt.Multi2 (program 57, round 87): the input DC blocker (state ring[07] -> [06] stored at 0x019, y ring[1c] stored
    at 0x015) sits in the dead band, and the compressor / wah / chorus / delay after it keep its DC moving; fixing it alone
    leaves only a constant DC that the XP removes (the delay's own blocker can stay). The words cannot move (parameter
    slots everywhere, written by the type's update function from literal addresses), so the correction runs at the end of
    the pass, from the stored y and state (neither is rewritten after 0x019), in the pad 0x169 and the free tail (A is
    free after the stock L-out store reads its history, B after the R-out store):
        168  R[79] <- A (stock)        169  A = R[1c] (y)          16a  R[77] <- B (stock)
        16b  B = 2                     16c  B += R[06] (s + L)     16d  jmp.nonneg A (y) -> 170 (framework)
        16e  - (delay slot)            16f  R[06] <- B (s + L + 2, only when y < 0)
    Hardware rules (round 85): one delay slot, the jump word writes A (A is not used after it here)."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x16a and img[0x169] == 0
    assert img[0x168] == 0x087900 and img[0x16a] == 0x107700 and img[0x019] == 0x080600 and img[0x015] == 0x081cff
    patch = {0x169: 0x209c20, 0x16b: 0x600102, 0x16c: 0x408620, 0x16d: jmp_stock('nonneg', FRAMEWORK), 0x16e: 0,
             0x16f: 0x100600}
    for sl, w in patch.items():
        img[sl] = w
    return img[BASE:LAST + 1]


def sign_fix(img, ycell, scell, acc, a, e, f, i, e2=None, k=2):
    """the DC-blocker correction without a jump (round 89), so it can sit in free words mid-program where the
    accumulator acc is unused from a to i - 3 (the jump forms only work in the free tail):
        a    acc = R[y] * 0                 a+1  acc += low byte 1 of R[y] (t = floor(y / 32768))
        e    R[75] <- acc; acc = R[75] / 128 (floor: t / 128 = floor(y / 2^22), -1 for -2^22 <= y < 0, else 0)
        e2   R[75] <- acc; acc = R[75] * -2 (ring[75] is the programs' write-before-read scratch; e >= a + 4, e2 >= e + 3)
        f    acc += R[s]                    i    R[s] <- acc (s + 2 when y < 0 and |y| < 2^22; i >= f + 3)
    k (1-4, default 2) is the amount added when y < 0 (a resonant section's state needs more than a blocker's).
    Without e2 the * -2 sits at e and the correction is -2 floor(y / 32768): it then grows with |y| while playing (-56 dB
    difference); with e2 it is the ideal correction (tools/dsp/lsp_signfix.py FORM=2). ERAM address digits of the words
    used are kept; a + 1 must not be in an ERAM window, and the program word after it must not use an immediate (an
    immediate right after a low-byte word adds 0 on the hardware)"""
    used = (a, a + 1, e, f, i) + (() if e2 is None else (e2,))
    assert all(img[x] & 0xf8ffff == 0 for x in used) and img[a + 1] == 0
    assert a + 4 <= e < f and i >= f + 3 and (e2 is None or e + 3 <= e2 < f)
    bb, st = (0x40, 0x10) if acc == 'B' else (0, 0x08)
    img[a] |= (0x20 | bb) << 16 | (0x80 | ycell) << 8
    img[a + 1] = (0xc0 | 0x20 * (acc == 'B')) << 16 | 0x5001
    if e2 is not None:
        img[e] |= (0x20 | bb | st) << 16 | 0x7501
        e = e2
    img[e] |= (0x20 | bb | st) << 16 | 0xf500 | (-32 * k) & 0xff      # * -k (shift 5; k = 1-4)
    img[f] |= bb << 16 | (0x80 | scell) << 8 | 0x20
    img[i] |= st << 16 | scell << 8
    return img


def add_const(img, cell, k, acc, a, i):
    """R[cell] += k after the program stored it (round 89): acc = R[cell] at a, acc += k (immediate) at a + 1, R[cell] <- acc
    at i (>= a + 4; acc unused by the program from a + 2 to i - 3). Moves a feedback filter's zero-input stuck states (floor
    rounding: a limit cycle or a dead band below 0) to small positive values, which the ERAM write floors to 0 (steps of
    16). The immediate must not directly follow a low-byte word (50 / d0): there it adds 0 on the hardware (round 89,
    lspprobe set 17), which is why a single bias word inside the filter's sum did nothing."""
    assert all(img[x] & 0xf8ffff == 0 for x in (a, a + 1, i)) and i >= a + 4
    assert not (img[a - 1] >> 16 & 0xd8 == 0xc0 and img[a - 1] >> 8 & 0x3f == 0x10)
    bb, st = (0x40, 0x10) if acc == 'B' else (0, 0x08)
    img[a] |= (0x20 | bb) << 16 | (0x80 | cell) << 8 | 0x20
    img[a + 1] |= bb << 16 | 0x0100 | k
    img[i] |= st << 16 | cell << 8
    return img


def hand43(words):
    """OD / Rotary (program 43, rounds 87 / 89): both input DC blockers sit in the dead band and the overdrive amplifies
    their DC: R (state ring[06] -> [05] stored at 0x021, y / 2 stored to ring[0d] at 0x022) and L (state ring[08] ->
    [07] stored at 0x015, y stored to ring[20] at 0x011). Round 87 fixed R alone (a jump in the free tail) and the
    hardware kept a small residual; the tail has no room for two, so both use sign_fix mid-program
    (lsp_signfix.py, the Python model equals the ideal correction)."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x16c and img[0x16c] == 0x087700
    assert img[0x021] == 0x080500 and img[0x022] == 0x300d76 and img[0x015] == 0x080700 and img[0x011] == 0x0820ff
    sign_fix(img, 0x0d, 0x05, 'A', 0x87, 0x8b, 0x90, 0x93, e2=0x8f)
    sign_fix(img, 0x20, 0x07, 'A', 0xd9, 0xdd, 0xe1, 0xe4, e2=0xe0)
    add_const(img, 0x0f, 4, 'A', 0x6e, 0x72)       # the rotary input's 2nd-order filter (0x022-0x02b, y to ring[0f])
    add_const(img, 0x13, 2, 'A', 0x9b, 0x9f)       # the low-pass before the 512 ms line (0x032-0x037, ring[13])
    return img[BASE:LAST + 1]


def hand63(words):
    """PH / Rotary (program 63, rounds 87 / 89): the input DC blocker (state ring[11] -> [10] stored at 0x015, y / 2
    stored to ring[16] at 0x016) and the rotary section's (state ring[33] -> [32] stored at 0x113, y stored to ring[76]
    at 0x10e) both stop in the dead band; round 87 fixed the input one alone (in the tail) and the hardware kept a small
    residual circling the rotary's ~220-sample delay. Both use sign_fix mid-program (lsp_signfix.py)."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x168 and img[0x168] == 0x087700
    assert img[0x015] == 0x081000 and img[0x016] == 0x301676 and img[0x113] == 0x103200 and img[0x10e] == 0x4876ff
    sign_fix(img, 0x16, 0x10, 'A', 0x4a, 0x4f, 0x56, 0x59, e2=0x53)
    sign_fix(img, 0x76, 0x32, 'B', 0x116, 0x11a, 0x120, 0x123, e2=0x11f)
    add_const(img, 0x18, 4, 'A', 0x5a, 0x5e)       # the 2nd-order filter after the input blocker (0x016-0x01f, ring[18])
    add_const(img, 0x1c, 2, 'A', 0x5c, 0x60)       # the low-pass before the 512 ms line (0x026-0x02b, ring[1c])
    return img[BASE:LAST + 1]


def tail_fix(img, at, ycell, scell):
    """the end-of-pass correction as six words at 'at' (even; A and B free there, the jump lands on at + 6):
        A = R[y]; B = 2; B += R[s]; jmp.nonneg A -> at + 6; - (delay slot); R[s] <- B (s + 2, only when y < 0)
    y and s must keep their values from where the blocker stored them to the end of the pass"""
    assert at % 2 == 0 and all(img[x] == 0 for x in range(at, at + 6))
    img[at:at + 6] = [0x200020 | ((0x80 | ycell) << 8), 0x600102, 0x400020 | ((0x80 | scell) << 8),
                      jmp_stock('nonneg', at + 6), 0, 0x100000 | (scell << 8)]
    return img


def hand62(words):
    """Rotary Multi (program 62, round 87): the rotary section's DC blocker (state ring[08] -> [07] stored at 0x070, y
    stored to ring[20] by B at 0x06c) sits in the dead band (the input one does not matter: XPTRACE_LSP_FIXCELLS).
    The program ends at 0x15b; the correction goes to the free tail (tail_fix at 0x15c)."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x15b and img[0x070] == 0x080700 and img[0x06c] == 0x1020ff
    return tail_fix(img, 0x15c, 0x20, 0x07)[BASE:LAST + 1]


def sign_fixes(img, spec):
    """several sign_fix from lsp_signfix.py's PRE notation: "y,s,X,a,e,f,i,e2[,k];..." (hex, k decimal), in that order"""
    for item in spec.split(';'):
        q = item.split(',')
        y, sc, acc = int(q[0], 16), int(q[1], 16), q[2]
        a, e, f, i, e2 = (int(x, 16) for x in q[3:8])
        sign_fix(img, y, sc, acc, a, e, f, i, e2=e2, k=int(q[8]) if len(q) > 8 else 2)
    return img


def hand4(words):
    """Distortion (program 4, round 89): the input DC blocker (state ring[07] -> [06] stored at 0x019, y to ring[10] at
    0x015) and the two filters after it stop below 0 at zero input (dead bands of the floor rounding): the high-pass
    (y = 0.94 (x - x1) + 0.875 y1, ring[11], stuck at -7) and the low-pass (0.73, ring[13], stuck at -11). The x2400 gain
    of the distortion makes them a constant residual (hardware rms 72, emulator 73.5). 's += 2 when negative' on all
    three (the filters' state is their own output cell) brings every cell to 0 (emulator, XPTRACE_LSP_FIXCELLS +
    lsptrack); placements from lsp_signfix.py FORM=2, chained."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x019] == 0x080600 and img[0x015] == 0x0810ff and img[0x01f] == 0x08117f and img[0x025] == 0x28934c
    sign_fixes(img, '10,06,A,99,9d,a1,a4,a0;11,11,A,a2,a6,aa,ad,a9;13,13,A,a7,ab,af,b2,ae;'
                    '25,25,A,b0,b4,b8,bb,b7,4;'        # + the 97 Hz peaking EQ's state (ring[25], +4: its limit cycle)
                    '25,25,A,bc,c0,c4,c7,c3,4')        # 2026-10-20: the same again (+8 in all, see hand42)
    return img[BASE:LAST + 1]


def hand42(words):
    """OD1 / OD2 (program 42, round 89): both channels as Distortion (hand4). R (OD2): blocker (state ring[09] -> [08],
    y ring[15]), high-pass ring[16], low-pass ring[18]. L (OD1): blocker (ring[07] -> [06], y ring[0a]), high-pass
    ring[0b], a second high-pass ring[0c], low-pass ring[0d]. Fixing R's blocker alone left R's filters at -7 / -11
    (hardware R rms 84); all seven bring every cell to 0 (emulator); placements from lsp_signfix.py FORM=2, chained.
    2026-10-20 (WYED-M_k.mid paused at 0:56, Build 0082): on the hardware the R peaking EQ (y = 0.950 x - 1.849 x1 + 0.904 x2
    + 1.849 y1 - 0.854 y2, ring[4e]-[52]) stayed at about -124 in a 16-sample limit cycle (a 2 kHz square of 157 LSB at
    the output): the floor bias of its words is about -4.7 a sample there, more than the +4, so y never crossed 0 (the
    emulator's bias is smaller and it reached 0). The same correction a second time in the free tail (+8 in all, written
    live into the stuck module) took L and R to exact 0 within 0.5 s. L's EQ (ring[25]) gets the second one as well."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x015] == 0x080600 and img[0x097] == 0x080800 and img[0x09d] == 0x08167f and img[0x0a3] == 0x28984c
    sign_fixes(img, '15,08,A,10b,110,114,118,113;16,16,A,11b,11f,123,126,122;18,18,A,11d,121,125,128,124;'
                    '0a,06,A,129,12d,131,134,130;0b,0b,A,12b,12f,133,136,132;0c,0c,A,137,13b,13f,142,13e;'
                    '0d,0d,A,139,13d,141,144,140;'
                    '25,25,A,145,149,14d,150,14c,4;50,50,A,147,14b,14f,152,14e,4;'   # + both peaking EQs' states (+4)
                    '50,50,A,153,157,15b,15e,15a,4;25,25,A,15f,163,167,16a,166,4')   # 2026-10-20: the same again (+8)
    return img[BASE:LAST + 1]


def hand55(words):
    """GTR Multi 3 (program 55, round 90): its OD section is Distortion's (hand4): the input DC blocker (state ring[07],
    y ring[41]), the high-pass (ring[42]) and the low-pass (ring[44]) stop below 0, and the tone filter (t1 ring[47])
    stops at -25 / -106. Unlike Distortion the DC then goes on into ERAM (the chorus / flanger with an LFO-swept tap and
    the 672 ms delay), where the floored ERAM words and the moving tap turn it into a never-ending wobble (hardware rms 57
    at seed 0; the emulator stopped at other values and stayed silent). The second tone-filter cell (ring[49]) found no
    room. Placements from lsp_signfix.py FORM=2, chained.
    Round 91: what the hardware kept (rms 55, tones at the chord's pitches) repeats every 5121 samples = the delay line
    as the type sets it (written at ERAM 16384 by 0x167, read at 21504 by 0x164: 160 ms). Its feedback holds a frozen
    pattern of -16 / -17 ERAM steps, because the two DC blockers after the OD stop below 0: the one before the chorus
    (state ring[09] stored by B at 0x103, y in ring[75]) and the one in the delay's feedback (state ring[0b] stored at
    0x165): DC from both circles through the floored ERAM words. Correcting both states (+2 when negative) leaves the
    lines at one constant step instead (the model, from the emulator's idle state). No room after the stores, so both
    corrections sit early in the next pass on ring[0a] / ring[0c], before their first reads at 0x0f9 / 0x15c
    (lsp_signfix.py ORACLE=09,09 / 0b,0b). The second state-variable filter (ring[3e] / ring[40]: a -60 kick rings on at
    ~525 Hz in the model) was tried first (Build 0059): hardware 9 of 12 left, no better, dropped."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x06d] == 0x4841ff and img[0x078] == 0x100700 and img[0x074] == 0x08427f and img[0x07a] == 0x28c450
    sign_fixes(img, '41,07,A,112,116,11a,11d,119;42,42,A,13e,142,146,149,145;44,44,B,7b,7f,84,87,82;'
                    '47,47,B,132,137,141,144,13a;0a,0a,A,0f,13,17,1a,16;0c,0c,B,23,27,35,38,34')
    return img[BASE:LAST + 1]


def hand26(words):
    """Gate Reverb (program 26, round 90): the input DC blocker (state ring[08] -> ring[07] stored at 0x01a) writes its
    output straight into ERAM (0x014) and keeps y only in the scratch ring[75]; it stops below 0 (the whole ring filled
    with -228 or so) and the reverb turns that into a residual (emulator 6 of 12 stimuli, hardware 1 of 2). With the
    input silent y equals the state, so 'state += 2 when the state < 0' (y cell = state cell): every cell 0 and silence
    for all 12 stimuli (emulator, XPTRACE_LSP_FIXCELLS 07:07). Placement from lsp_signfix.py FORM=2."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x01a] == 0x0a0700 and img[0x011] == 0x008820 and img[0x017] == 0x008820
    sign_fixes(img, '07,07,A,129,12d,131,134,130')
    return img[BASE:LAST + 1]


def hand20(words):
    """3 Tap Delay (program 20, round 90): as Gate Reverb (hand26), the input DC blocker (state ring[08] -> ring[07]
    stored at 0x01c) writes into ERAM (0x016) and keeps y only in scratch, with the delay's feedback (ring[0c] * 0.31)
    added at its input; 'state += 2 when the state < 0'. Emulator: output silent for all 12 stimuli (6 before), the
    -16 ERAM floor still circulates inside; hardware 3 of 11 stimuli kept a residual before."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x01c] == 0x0a0700 and img[0x011] == 0x208820 and img[0x019] == 0x028820
    sign_fixes(img, '07,07,A,57,5b,5f,62,5e')
    return img[BASE:LAST + 1]


def hand25(words):
    """Reverb (program 25, round 90): as Gate Reverb (hand26), the input DC blocker (state ring[08] -> ring[07] stored at
    0x018) keeps y only in scratch; 'state += 2 when the state < 0'. Before: emulator 8 of 12 stimuli, hardware 7 of 12
    with a sparse residual (single samples up to 102); after: emulator 12 of 12 silent."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x018] == 0x080700 and img[0x010] == 0x008820 and img[0x015] == 0x008820
    sign_fixes(img, '07,07,A,10d,111,115,118,114')
    return img[BASE:LAST + 1]


def hand21(words):
    """4 Tap Delay (program 21, round 90): as 3 Tap Delay (hand20), the input DC blocker (state ring[08] -> ring[07]
    stored at 0x01c) writes into ERAM and keeps y only in scratch; 'state += 2 when the state < 0'. The hardware kept a
    residual at stimulus 1 (Build 0056)."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x01c] & 0xf8ffff == 0x080700
    sign_fixes(img, '07,07,A,6b,6f,73,76,72')
    return img[BASE:LAST + 1]


OD_DS_FAMILY_A = ('10,06,A,b8,bc,c0,c3,bf;11,11,A,fa,fe,102,105,101;13,13,A,127,12b,12f,132,12e;'
                  '25,25,A,129,12d,131,134,130,4')             # programs 27 / 28 / 30 / 31 (-> Chorus / Flanger)
OD_DS_FAMILY_B = ('10,06,A,da,de,e2,e5,e1;11,11,A,dc,e0,e4,e7,e3;13,13,A,e8,ec,f0,f3,ef;'
                  '25,25,A,ea,ee,f2,f5,f1,4')                  # programs 29 / 32 (-> Delay)
# DS -> Delay (program 32, round 91): the blocker in the 250 ms delay's feedback (state ring[08] stored at 0x0a1, y in
# ring[76]) holds the delay line at one floored step (-16 / -17); the hardware kept it as a 250 ms pattern (stimulus 4,
# rms 56, Build 0061). 'state += 2 when y < 0' (the model, from the emulator's idle state: the line goes to 0)
DS_DELAY = OD_DS_FAMILY_B + ';76,08,A,f6,fa,fe,101,fd'


def hand_od_ds(spec):
    """OD -> Chorus / Flanger / Delay and DS -> Chorus / Flanger / Delay (programs 27-32, round 90): the front is
    Distortion's (hand4) with the same ring cells (blocker y ring[10] / state ring[06], high-pass ring[11], low-pass
    ring[13], the 97 Hz peaking EQ ring[25]); the same four corrections. The stuck DC otherwise feeds the chorus /
    flanger LFO or the delay (hardware residuals at stimulus 1 for OD -> Chorus / Flanger and DS -> Flanger, emulator
    2 of 12 for DS -> Delay). Placements from lsp_signfix.py FORM=2 on programs 27 / 32, the free and parameter layouts
    checked and the model compared with the ideal for each program."""
    def fix(words):
        img = [0] * (LAST + 1)
        img[BASE:BASE + len(words)] = words
        assert img[0x015] == 0x0810ff and img[0x019] == 0x080600 and img[0x01f] & 0xffff00 == 0x081100 and img[0x07a] & 0xffff00 == 0x28a500
        sign_fixes(img, spec)
        return img[BASE:LAST + 1]
    return fix


def hand36(words):
    """Chorus -> Delay (program 36, round 91): the hardware kept a 250 ms pattern (5 of 12 stimuli, rms 52-59, Build
    0061): the delay line (written at ERAM 16384 by 0x093, read at 24384 by 0x0a0) holds floored -14 .. -17 steps, fed
    by the input DC blocker (state ring[07] stored at 0x019) and the blocker in the delay's feedback (state ring[09]
    stored at 0x092, y in ring[76]), both stopped below 0. 'state += 2 when < 0' on the input one and 'state += 1 when y
    < 0' on the feedback one bring the line to 0 in the model (from the emulator's idle states); both in the free tail."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert BASE + len(words) - 1 == 0x0ca and img[0x019] & 0xffff00 == 0x080700 and img[0x092] & 0xffff00 == 0x080900
    sign_fixes(img, '07,07,A,cb,cf,d3,d6,d2;76,09,A,d7,db,df,e2,de,1')
    return img[BASE:LAST + 1]


def hand61(words):
    """Keyboard Multi (program 61, round 91): the hardware kept a 100 ms pattern (2 of 12 stimuli, rms 30-33, Build 0061):
    the delay (written at ERAM 16384 by 0x162, read at 19584 by 0x160) holds floored -12 .. -14 steps. Its feedback DC
    blocker (state ring[0d] stored at 0x161, read as ring[0e] at 0x158 / 0x15c; y only in the scratch ring[75], then in
    B from 0x15f to 0x169) has y below 0 with the state not negative, so a state-sign correction does nothing; 'state +=
    1 when y < 0' leaves the line at one constant step (the model, from the emulator's idle states). The program ends at
    0x16e with no room after the store: B (= y) is copied to the spare ring[44] at the free 0x167, and the correction runs
    early in the next pass on ring[45] / ring[0e] (lsp_signfix.py EXTRA=167:104400 ORACLE=44,0d K=1)."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x15f] == 0x64f520 and img[0x161] == 0x080d00 and img[0x16a] == 0x607e7f and img[0x167] == 0
    img[0x167] |= 0x104400                         # ring[44] <- B (y)
    sign_fixes(img, '45,0e,A,0a,0e,12,15,11,1')
    return img[BASE:LAST + 1]


def hand49(words):
    """3D Delay (program 49, rounds 90 / 91): the input DC blocker sits inside the delay's feedback (ring[0a] * 0.31 added
    at its input; state ring[06] -> ring[05] stored at 0x019, y also stored to ring[07] at 0x020, which is what goes to
    the ERAM write at 0x023 - and that write sweeps all of ERAM, so the whole ERAM fills with the floored -15 / -16 / -17
    steps of a stuck y near -258). Round 90 tried 'state += 2 when the state < 0' (Build 0058): no change on the hardware
    (2 of 12 left, as without it). Round 91: the state then stops at 0 with y still slightly below 0 (ERAM -16 for good);
    'state += 1 when y < 0' (emulator ideal 05:07:1) leaves all 12 stimuli silent and 5 of them with nothing moving inside
    (amount 2: 4 of 12 left, the dithering around 0 is too coarse). Same words as round 90, y = ring[07], k = 1."""
    img = [0] * (LAST + 1)
    img[BASE:BASE + len(words)] = words
    assert img[0x019] == 0x080500 and img[0x010] & 0xf8ffff == 0x208620 and img[0x020] == 0x28077f
    sign_fixes(img, '07,05,A,ad,b1,b5,b8,b4,1')
    return img[BASE:LAST + 1]


HAND = {4: hand4, 20: hand20, 21: hand21, 27: hand_od_ds(OD_DS_FAMILY_A), 28: hand_od_ds(OD_DS_FAMILY_A),
        29: hand_od_ds(OD_DS_FAMILY_B), 30: hand_od_ds(OD_DS_FAMILY_A), 31: hand_od_ds(OD_DS_FAMILY_A), 32: hand_od_ds(DS_DELAY), 36: hand36, 25: hand25, 26: hand26, 42: hand42, 55: hand55, 60: hand60, 57: hand57, 43: hand43, 63: hand63, 62: hand62, 49: hand49, 61: hand61}
