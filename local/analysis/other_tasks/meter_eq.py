#!/usr/bin/env python3
"""メーターの棒の stub (0x2b7800) を 2 つの像で同じ (レベル, ピーク) の組で呼び、裏の絵の列が同じになるかを比べる (2026-12-19、Build 0167)。

    local/venv/bin/python local/analysis/other_tasks/meter_eq.py A.bin B.bin
描く前に 33 行を 0x55 で埋めておき、書き残しも見つける。16 パートの列を 1 組ずつ使い、16 組ごとに RAM を吐き出す。
"""
import os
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

FB, TOP, ROWS = 0x10549f0, 15, 33
lv = list(range(-3, 128))           # 128 以上と、範囲外のピークは元の関数へ戻す (新旧とも同じ命令)。試しの道具の積みの中身で結果が変わるので比べない
pk = sorted(set([0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 15, 16, 20, 31, 32, 33, 47, 48, 50, 63, 64, 65, 79, 80, 95, 96, 100, 111, 112, 120, 124, 125, 126, 127]))
combos = [(l, p) for l in lv for p in pk]
groups = [combos[k:k + 16] for k in range(0, len(combos), 16)]


def run(image):
    tmp = tempfile.mkdtemp()
    lines = ['wait 64000']                      # 起動を済ませる
    fill = 'pokeram %x ' % (FB + TOP * 27) + ' '.join(['55'] * (ROWS * 27))
    for g, grp in enumerate(groups):
        lines.append(fill)
        for part, (l, p) in enumerate(grp):
            lines.append(f'callram 2b7800 {part} {l} {p} 0')
        lines.append(f'dumpram {tmp}/g{g}.bin')
    subprocess.run([X.DRIVER, B.emu_roms(image), X.WAVE, os.devnull], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    out = []
    for g, grp in enumerate(groups):
        ram = open(f'{tmp}/g{g}.bin', 'rb').read()
        for part, c in enumerate(grp):
            col = bytes(ram[FB - 0x1000000 + (TOP + k) * 27 + 8 + part] for k in range(ROWS))
            out.append((c, col))
        os.remove(f'{tmp}/g{g}.bin')
    return out


a, b = run(sys.argv[1]), run(sys.argv[2])
bad = [(c, x.hex(), y.hex()) for (c, x), (_, y) in zip(a, b) if x != y]
left = sum(1 for _, x in b if 0x55 in x)
print(f'{len(combos)} 組、違い {len(bad)}、書き残し (0x55 が残った列) A {sum(1 for _, x in a if 0x55 in x)} / B {left}')
import collections
print("違いの組のピーク:", sorted(collections.Counter(c[1] for c, _, _ in bad).items()))
print("違いの組のレベル:", sorted(set(c[0] for c, _, _ in bad))[:12], "...")
for c, x, y in bad[:3]:
    print(' ', c, x, y)
