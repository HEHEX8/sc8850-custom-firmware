#!/usr/bin/env python3
"""1 ビットの絵を描く 0x27380c: 元と blitfast の新しい関数を、同じ状態から同じ引数で呼び、裏の絵を比べる (2026-12-19、Build 0170)。

    local/venv/bin/python local/analysis/other_tasks/blit_eq.py NEW.bin [組の数=400] [種=1]
NEW.bin の 0x27380c の跳び口を元に戻した像 (新しい関数は置いたまま) で、起動の 10 秒後から、乱数で作った絵の記述
(幅 1〜40、高さ 1〜10、x 0〜150、y 0〜60、白黒の逆 0/1) と絵のバイトを PLAY の積みの底 (0x1050010〜、使われない深さ) に
pokeram で置き、callram で呼び、1 組ごとに RAM を吐き出す。積みの区画 0x1050000〜0x1051800 は比べない。
"""
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in ('tools', 'tools/common', 'tools/firmware', 'tools/custom'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_bench as B  # noqa: E402
import sc8850_blitfast as BF  # noqa: E402

new = sys.argv[1]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 400
rnd = random.Random(int(sys.argv[3]) if len(sys.argv) > 3 else 1)
img = bytearray(open(new, 'rb').read())
old = open(str(ROOT / 'local/builds/build169/R01678145_custom_b0169.bin'), 'rb').read()
img[BF.ENTRY - BF.BASE:BF.ENTRY - BF.BASE + 12] = old[BF.ENTRY - BF.BASE:BF.ENTRY - BF.BASE + 12]
timg = tempfile.mktemp(suffix='.bin')
open(timg, 'wb').write(img)

DESC, BMP = 0x1050010, 0x1050020
cases = []
for _ in range(n):
    w, h = rnd.randint(1, 40), rnd.randint(1, 10)
    x, y = rnd.randint(0, 161 - w), rnd.randint(0, 64 - h)
    inv = rnd.choice([0, 0, 1])
    bmp = bytes(rnd.getrandbits(8) for _ in range(((w + 7) >> 3) * h + 2))
    cases.append((x, y, w, h, inv, bmp))


def run(fn):
    d = tempfile.mkdtemp()
    out = ['wait 32000']
    for k, (x, y, w, h, inv, bmp) in enumerate(cases):
        desc = bytes([w, h, 0, 0]) + BMP.to_bytes(4, 'big')
        out += [f'pokeram {DESC:x} ' + ' '.join(f'{v:02x}' for v in desc), f'pokeram {BMP:x} ' + ' '.join(f'{v:02x}' for v in bmp),
                f'callram {fn:x} {x} {y} {DESC} {inv}', f'dumpram {d}/r{k}.bin']   # callram の r4〜r7 は 10 進、pokeram は 1 バイトずつ
    subprocess.run([X.DRIVER, B.emu_roms(timg), X.WAVE, os.devnull], input='\n'.join(['writes 0'] + out) + '\n',
                   text=True, capture_output=True)
    return d


da, db = run(BF.ENTRY), run(BF.ORG)
os.remove(timg)
bad = changed = 0
prev = None
for k, c in enumerate(cases):
    a, b = open(f'{da}/r{k}.bin', 'rb').read(), open(f'{db}/r{k}.bin', 'rb').read()
    os.remove(f'{da}/r{k}.bin'); os.remove(f'{db}/r{k}.bin')
    if prev is not None and a[0x549f0:0x550b0] != prev:   # 元の関数で裏の絵が変わった組 (試しが効いているか)
        changed += 1
    prev = a[0x549f0:0x550b0]
    diff = [i for i in range(len(a)) if a[i] != b[i] and not (0x50000 <= i < 0x51800)]
    if diff:
        bad += 1
        if bad <= 5:
            print('違い', c[:5], len(diff), 'B', ' '.join(f'{0x1000000 + i:x}' for i in diff[:8]))
print(f'{n} 組で違い {bad} 組 (元の関数で裏の絵が変わった組 {changed})')
