#!/usr/bin/env python3
"""液晶への転送 0x274012 を 2 つの像で呼び、送り元 0x10550b0 の 1,728 B と DMAC の設定が同じになるかを比べる (2026-12-19、Build 0167)。

    local/venv/bin/python local/analysis/other_tasks/flush_eq.py A.bin B.bin
裏の絵 0x10549f0 を乱数で埋め、送り元を 0x55 で埋め、DMA の終わりの印 (0xffff86dc の bit 1) を立ててから呼ぶ。
"""
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in ('tools', 'tools/common', 'tools/firmware'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_bench as B  # noqa: E402

FB, SEND, N = 0x10549f0, 0x10550b0, 1728


def run(image, seed):
    rnd = random.Random(seed)
    pat = bytes(rnd.randrange(256) for _ in range(N))
    tmp = tempfile.mktemp()
    lines = [f'wait {64000 + 37 * seed}', f'pokeram {FB:x} ' + ' '.join(f'{b:02x}' for b in pat),
             f'pokeram {SEND:x} ' + ' '.join(['55'] * N), 'peek16 ffff86dc', 'peek16 ffff86de',
             'callram 274012 0 0 0 0', f'dumpram {tmp}'] + [f'peek16 {a:x}' for a in range(0xffff86d0, 0xffff86e0, 2)]
    p = subprocess.run([X.DRIVER, B.emu_roms(image), X.WAVE, os.devnull], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    ram = open(tmp, 'rb').read()
    os.remove(tmp)
    regs = [l for l in p.stdout.splitlines() if l.startswith('K ')]
    return pat, ram[SEND - 0x1000000:SEND - 0x1000000 + N], ram, regs


for seed in (1, 2, 3, 5, 8):
    pa, sa, ra, ka = run(sys.argv[1], seed)
    pb, sb, rb, kb = run(sys.argv[2], seed)
    diff = sum(1 for x, y in zip(ra, rb) if x != y)
    where = sorted({(0x1000000 + i) >> 8 for i, (x, y) in enumerate(zip(ra, rb)) if x != y})
    print(f'種 {seed}: 送り元 A==絵 {sa == pa}  B==絵 {sb == pb}  A==B {sa == sb}  DMAC 同じ {ka[2:] == kb[2:]}  RAM の違い {diff} B (256 B の区画 {[hex(w << 8) for w in where]})')
