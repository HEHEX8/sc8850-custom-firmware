#!/usr/bin/env python3
"""像の中で、RTOS の区画 (0xfffff000-0xfffff374) を指す本物の定数 (mov.l @(disp,PC) で読まれている 4 B) を探す (2026-12-19)。

    local/venv/bin/python local/analysis/rtos_area/lits.py IMAGE.bin [BASE=0x200000]
定数ごとに、読む命令の番地と、どの TCB の何バイト目かを出す。
"""
import collections
import sys

img = open(sys.argv[1], 'rb').read()
base = int(sys.argv[2], 16) if len(sys.argv) > 2 else 0x200000
NAMES = ['USB0', 'ASGN', 'PLAY', 'SCRX', 'PRON', 'DISP', 'MAIN', 'POLL', 'EFCT', 'SERV', 'idle']
readers = collections.defaultdict(list)
for o in range(0, len(img) - 1, 2):
    w = int.from_bytes(img[o:o + 2], 'big')
    if w >> 12 == 0xd:                       # mov.l @(disp,PC),Rn
        la = ((base + o + 4) & ~3) + (w & 0xff) * 4
        if base <= la < base + len(img) - 3:
            v = int.from_bytes(img[la - base:la - base + 4], 'big')
            if 0xfffff000 <= v < 0xfffff374:
                readers[la].append(base + o)


def what(v):
    if v >= 0xfffff088:
        i, k = divmod(v - 0xfffff088, 0x44)
        return f'{NAMES[i]}+{k:#x}'
    return f'頭の区画+{v - 0xfffff000:#x}'


by = collections.defaultdict(list)
for la, rs in sorted(readers.items()):
    v = int.from_bytes(img[la - base:la - base + 4], 'big')
    by[what(v).split('+')[0]].append((la, v, rs))
for k in by:
    print(f'== {k}: {len(by[k])} 個')
    for la, v, rs in by[k]:
        print(f'   定数 {la:x} = {v:x} ({what(v)})  読む命令 ' + ' '.join(f'{r:x}' for r in rs[:4]))
