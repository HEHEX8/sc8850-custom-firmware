#!/usr/bin/env python3
"""Second step of the EFX source fix (after tools/custom/lsp_blockfix.py): decaying recursions (first-order high /
low pass sections, feedback taps) whose state the LSP's floor rounding holds at a small negative value.
For a recursion v = floor(p v + ...) adding 1 whenever v < 0 makes it decay to exactly 0 again (v rises
strictly while negative), and changes nothing for v >= 0.

The nudges run in the program's free tail, where neither accumulator is live any more (the framework at
0x170 starts with replacing ops), as a block per state cell c (memOffs as the program stores it):

    i    A = R[c] * 1.0         i+3  jmp.nonneg A (R[c]) -> i+6     i+4  -  (delay)
    i+5  A += 1                 i+6  -                              i+7  -
    i+8  R[c] <- A              (i even; nine words, the last one may overlap the next block's first)

Which cells to nudge is searched with the fast model (tools/dsp/lspfast.py): stuck idle states are made with
noise bursts; a cell is kept when it brings the idle output closer to true zero (0..255 = 0 at the XP)
and the output difference against the unpatched program on test signals stays small. Cells used by LFOs,
envelopes or gains show up as large differences and are not taken.

    local/venv/bin/python tools/custom/lsp_tailfix.py [program numbers]
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import lsp_blockfix as B  # noqa: E402
from lspfast import Fast  # noqa: E402

SKIP_CELLS = set(range(0x76, 0x80)) | {0x75}      # framework / audio cells and the common scratch


def store_cells(img):
    """memOffs that the program body stores to (MAC / MUL with a source), excluding scratch."""
    cells = set()
    for pc in range(B.BASE, B.FRAMEWORK):
        w = img[pc]
        if not w:
            continue
        ii = (w >> 16) & 0xff
        if ii & 0xe0 in (0xc0, 0xe0):
            continue
        if ii & 0x18:
            m = (w >> 8) & 0x7f
            if m not in SKIP_CELLS and not 1 <= m <= 4:
                cells.add(m)
    return sorted(cells)


def tail_start(prog):
    """First free (even) slot after a blockfix-patched program, after its tail jump if any."""
    return B.BASE + len(prog)


def add_nudges(prog, cells, step=1):
    """prog: blockfix output (words from slot 0x0a, possibly starting its tail with a jump to 0x170)."""
    img = [0] * B.BASE + list(prog)
    at = len(img) + (len(img) % 2)
    img += [0] * (at - len(img))
    # if the program has no tail jump yet (no blocks), the nudges follow it directly: the tail jump
    # then comes after them
    for c in cells:
        blk = [(0x20 << 16) | ((0x80 | c) << 8) | 0x20, 0, 0,
               B.jmp('nonneg', at + 6, src_a=True), 0,
               (0x00 << 16) | (0x01 << 8) | step,
               0, 0,
               (0x08 << 16) | (c << 8)]
        img += blk + [0]
        at += 10
    return img[B.BASE:]


def place(prog, cells):
    """Insert the nudge blocks before the blockfix tail jump (so they run on the normal path)."""
    img = [0] * B.BASE + list(prog)
    # a blockfix program ends with [tail jump, 0, blocks...]; find the tail jump to 0x170
    tj = None
    for pc in range(B.BASE, len(img)):
        if img[pc] == B.jmp('always', B.FRAMEWORK):
            tj = pc
            break
    body = img[:tj] if tj is not None else img
    rest = img[tj:] if tj is not None else []
    at = len(body) + (len(body) % 2)
    body += [0] * (at - len(body))
    for c in cells:
        body += [(0x20 << 16) | ((0x80 | c) << 8) | 0x20, 0, 0,
                 B.jmp('nonneg', at + 6, src_a=True), 0,
                 (0x00 << 16) | (0x01 << 8) | 1, 0, 0,
                 (0x08 << 16) | (c << 8), 0]
        at += 10
    if rest:
        # blockfix blocks jump to absolute addresses: rebuild them at the new place
        return None
    if len(body) > B.LAST + 1:
        return None
    return body[B.BASE:]


SR = 32000


def signals(seed):
    r = np.random.RandomState(seed)
    noise = (r.randn(SR // 2) * 600000).astype(np.int32)
    t = np.arange(SR) / SR
    tone = (np.sin(2 * np.pi * 220 * t) * 1500000 * np.exp(-t * 3)).astype(np.int32)
    return [np.concatenate([noise, np.zeros(SR * 2, np.int32)]), np.concatenate([tone, np.zeros(SR * 2, np.int32)])]


def evaluate(orig_img, new_img, seeds=(1, 2)):
    """(worst idle distance from true zero in XP LSB, max |difference| while sounding in XP LSB)"""
    worst, diff = 0, 0
    for seed in seeds:
        for x in signals(seed):
            a, b = Fast(orig_img), Fast(new_img)
            oa, _ = a.run(len(x), x, x)
            ob, _ = b.run(len(x), x, x)
            n = SR // 2 if len(x) > SR * 2 else SR
            diff = max(diff, int(np.abs(oa[:n].astype(np.int64) - ob[:n]).max()) / 256)
            tail = ob[-SR // 4:]
            worst = max(worst, max(0, -int(tail.min()), int(tail.max()) - 255) / 256)
    return worst, diff


def search(item):
    n, name, words = item
    fw = B.framework()
    prog, used, sites = B.patch(words)
    if prog is None:
        return n, name, None, f'{n:2d} {name:14s} no room for the blockfix'
    orig = B.full(words, fw)
    w0, d0 = evaluate(orig, B.full(prog, fw))
    worig, _ = evaluate(orig, orig)
    chosen, best = [], (w0, d0)
    cand = store_cells(B.full(prog, fw))
    limit = d0 * 1.5 + 8
    while best[0] > 0:
        trials = []
        for c in cand:
            if c in chosen:
                continue
            p2, _, _ = B.patch(words, chosen + [c])
            if p2 is None:
                continue
            w, d = evaluate(orig, B.full(p2, fw))
            if d <= limit and w < best[0]:
                trials.append((w, d, c))
        if not trials:
            break
        w, d, c = min(trials)
        chosen.append(c)
        best = (w, d)
    msg = (f'{n:2d} {name:14s} idle off {worig:.1f} -> blockfix {w0:.1f} -> nudges {best[0]:.1f} XP LSB'
           f'  (diff {best[1]:.1f}, sites {len(used)}/{len(sites)}, nudges {[hex(c) for c in chosen]})')
    return n, name, chosen, msg


if __name__ == '__main__':
    from concurrent.futures import ProcessPoolExecutor
    want = {int(x) for x in sys.argv[1:]}
    items = [(n, name, w) for n, name, w in B.programs()
             if (not want or n in want) and B.find_sites([0] * B.BASE + w)]
    with ProcessPoolExecutor(10) as ex:
        for n, name, chosen, msg in ex.map(search, items):
            print(msg, flush=True)
