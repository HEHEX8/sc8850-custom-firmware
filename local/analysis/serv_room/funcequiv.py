#!/usr/bin/env python3
"""元の関数と書き換えた関数を、曲の同じ時点の同じ状態から割り込みを止めて 1 回ずつ呼び、DRAM に最後に残る値を比べる。
progpatch は起動前に当たるので使わない。新しい関数のコード (フラッシュの空き) は呼ぶ直前に pokeram で置く (一度も実行していない番地なら効く)。

    SC8850_ROMS=<0158 の組> local/venv/bin/python local/analysis/serv_room/funcequiv.py SONG.mid 秒...
"""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
for p in ('tools', 'tools/common', 'tools/firmware', 'tools/custom'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_servtight as ST  # noqa: E402

smf, secs = sys.argv[1], [float(x) for x in sys.argv[2:]]
img = open(Path(X.ROMS) / 'sc8850_program.bin', 'rb').read()
code, lab = ST.build(img)
poke = [f'pokeram {ST.ORG + i:x} ' + ' '.join(f'{b:02x}' for b in code[i:i + 64]) for i in range(0, len(code), 64)]


def song(sec):
    out, t, lim = [], 0, int(sec * 32000)
    for l in S.script(smf, tail=0).lines[1:]:
        if l.startswith('wait '):
            n = min(int(l.split()[1]), lim - t)
            if n <= 0:
                break
            out.append(f'wait {n}')
            t += n
        else:
            out.append(l)
    return ['writes 0'] + out


def call(sec, fn, r4):
    tr = str(HERE / 'work' / 'funcequiv.trace')
    lines = song(sec) + poke + ['writerange 1000000 107e000', f'calltime {fn:x} {r4} 0', 'writerange 0 0']
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True,
                       env=dict(os.environ, XPTRACE_CALLSP='fffffb00', XPTRACE_WRITEPC='0 0', XPTRACE_CALLNOIRQ='1'))
    st = [l.split() for l in r.stdout.splitlines() if l.startswith('T ')][0]
    m = {}
    for x in (l.split() for l in r.stderr.splitlines() if l.startswith('W ')):
        ad, wd, v = int(x[2], 16), int(x[3]), int(x[4], 16)
        for i in range(wd):
            m[ad + i] = (v >> (8 * (wd - 1 - i))) & 0xff
    return int(st[4]), m


def ram32(sec, a):
    p = str(HERE / 'work' / 'funcequiv.ram')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.devnull], input='\n'.join(song(sec) + [f'dumpram {p}']) + '\n', text=True, capture_output=True)
    d = open(p, 'rb').read()
    return int.from_bytes(d[a - 0x1000000:a - 0x1000000 + 4], 'big')


for sec in secs:
    getter = ram32(sec, 0x10005c4)                  # ボイスの表の先頭を返す関数 (0x21f65c と同じ取り方)
    _, _ = call(sec, getter, 0)
    tr = str(HERE / 'work' / 'funcequiv.trace')
    lines = song(sec) + [f'calltime {getter:x} 0 0']
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True,
                       env=dict(os.environ, XPTRACE_CALLSP='fffffb00', XPTRACE_CALLNOIRQ='1'))
    vbase = int([l.split() for l in r.stdout.splitlines() if l.startswith('T ')][0][5], 16)
    for name, old, new, r4 in (('ボイスのループ', ST.VOICE_LOOP, lab['voice'], vbase), ('パートの見回り', ST.PART_LOOP, lab['part'], 0)):
        sa, ma = call(sec, old, r4)
        sb, mb = call(sec, new, r4)
        diff = sorted(a for a in set(ma) | set(mb) if ma.get(a) != mb.get(a))
        only_a = [a for a in diff if a not in mb]
        bad = [a for a in diff if a in mb or ma[a] != 0]
        # 元だけが書いたバイトは「0 を書いた」もので、しかもボイスの旗 +2 (先頭から 0x1e4 おき) であること
        flags = all((a - vbase - 2) % 0x1e4 == 0 and 0 <= a - vbase < 128 * 0x1e4 for a in only_a) if name.startswith('ボイス') else not only_a
        print(f'{sec:5.1f} 秒 {name}: 元 {sa} / 新 {sb} ステート ({(sb - sa) / sa * 100:+.1f} %)、書いたバイト 元 {len(ma)} / 新 {len(mb)}、'
              f'元だけが 0 を書いた {len(only_a)} (どれもボイスの旗 +2: {flags})、ほかの違い {len(bad)}')
        if bad:
            print('    違い', [(hex(a), ma.get(a), mb.get(a)) for a in bad[:8]])
