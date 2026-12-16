#!/usr/bin/env python3
"""xptrace の lspstate の書き出し (ring 128 + 累算器 6 + eramPos ほか 6 + ERAM 65536、どれも s32 LE) をまとめて見る (第 117 回)。
    local/venv/bin/python .../lsp_state.py FILE.bin ...      (FILE.bin は xptrace_probe.py --cmd "lspstate FILE.bin" で作る)"""
import sys
import numpy as np
for f in sys.argv[1:]:
    b = np.fromfile(f, np.int32)
    ring, acc, rest, eram = b[:128], b[128:134], b[134:140], b[-65536:]
    nz = {int(i): int(ring[i]) for i in np.nonzero(ring)[0]}
    print(f'{f}: ERAM 0 でない {np.count_nonzero(eram)} 最大 {np.abs(eram).max()} | ring {nz} | 累算器 {list(map(int, acc))} | '
          f'eramPos {rest[0]} 2 本目の差 {rest[1]} 係数 {rest[2]} {rest[3]} ERAM 書き込み {rest[4]} ジャンプ {rest[5]}')
