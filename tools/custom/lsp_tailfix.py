#!/usr/bin/env python3
"""EFX を元から直す 2 段目 (tools/custom/lsp_blockfix.py の後): LSP の切り捨て (floor) の丸めで、状態が小さな負の値に
留まる減衰の再帰 (1 次の高域 / 低域の段、帰還のタップ) を直す。
再帰 v = floor(p v + ...) では、v < 0 のたびに 1 を足すと、ちょうど 0 まで減衰し直す (負の間 v は
狭義に増える)。v >= 0 では何も変えない。

この押し (nudge) は、どちらのアキュムレーターももう生きていないプログラムの空きの尾で動く (0x170 の枠組みは
置き換えの演算で始まる)。状態のマス c ごとに 1 つの塊として置く (memOffs はプログラムが蓄えるとおり):

    i    A = R[c] * 1.0         i+3  jmp.nonneg A (R[c]) -> i+6     i+4  -  (delay)
    i+5  A += 1                 i+6  -                              i+7  -
    i+8  R[c] <- A              (i は偶数。9 語、最後の語は次の塊の最初と重なってよい)

どのマスを押すかは、速い模型 (tools/dsp/lspfast.py) で探す: 止まった無音の状態は雑音の
一吹きで作る。無音の出力を真の 0 (XP では 0..255 = 0) に近づけ、かつ試しの信号で直していないプログラムとの
出力の差が小さいままなら、そのマスを採る。LFO、エンベロープ、ゲインに使うマスは
大きな差として現れるので採らない。

    local/venv/bin/python tools/custom/lsp_tailfix.py [プログラム番号]
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import lsp_blockfix as B  # noqa: E402
from lspfast import Fast  # noqa: E402

SKIP_CELLS = set(range(0x76, 0x80)) | {0x75}      # 枠組み / 音声のマスと共通の作業域


def store_cells(img):
    """プログラムの本体が蓄える先の memOffs (源のある MAC / MUL)。作業域は除く。"""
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
    """blockfix を当てたプログラムの後の最初の空き (偶数) の枠。尾の跳びがあればその後。"""
    return B.BASE + len(prog)


def add_nudges(prog, cells, step=1):
    """prog: blockfix の出力 (枠 0x0a からの語。尾が 0x170 への跳びで始まることがある)。"""
    img = [0] * B.BASE + list(prog)
    at = len(img) + (len(img) % 2)
    img += [0] * (at - len(img))
    # プログラムにまだ尾の跳びがなければ (塊がない)、押しはその直後に続け、尾の跳びは
    # その後に来る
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
    """押しの塊を blockfix の尾の跳びの前に差し込む (普段の経路で動くように)。"""
    img = [0] * B.BASE + list(prog)
    # blockfix のプログラムは [尾の跳び, 0, 塊...] で終わる。0x170 への尾の跳びを探す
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
        # blockfix の塊は絶対番地へ跳ぶ: 新しい場所で作り直す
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
    """(真の 0 からの無音時の最悪の距離 (XP の LSB)、鳴っている間の最大の |差| (XP の LSB))"""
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
    msg = (f'{n:2d} {name:14s} 無音時のずれ {worig:.1f} -> blockfix {w0:.1f} -> 押し {best[0]:.1f} XP LSB'
           f'  (差 {best[1]:.1f}, 場所 {len(used)}/{len(sites)}, 押し {[hex(c) for c in chosen]})')
    return n, name, chosen, msg


if __name__ == '__main__':
    from concurrent.futures import ProcessPoolExecutor
    want = {int(x) for x in sys.argv[1:]}
    items = [(n, name, w) for n, name, w in B.programs()
             if (not want or n in want) and B.find_sites([0] * B.BASE + w)]
    with ProcessPoolExecutor(10) as ex:
        for n, name, chosen, msg in ex.map(search, items):
            print(msg, flush=True)
