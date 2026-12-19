#!/usr/bin/env python3
"""SERV の 1 巡 (0x21f65c) を曲の途中の時点で 1 回だけ呼び、1 命令ずつのステート数を区分ごとに集計する。

    SC8850_ROMS=<組> local/venv/bin/python local/analysis/serv_room/passtime.py SONG.mid 秒 [PATCH.txt]
区分: 枠のループの空振り / 枠の処理 / ボイスのループ / ボイスの処理 / 写し / 内蔵 ROM の計算 / そのほか
"""
import collections
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in ('tools', 'tools/common', 'tools/firmware'):
    sys.path.insert(0, str(HERE.parents[2] / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_load as LD  # noqa: E402

smf, sec = sys.argv[1], float(sys.argv[2])
prefix = [l for l in open(sys.argv[3]).read().splitlines() if l.strip()] if len(sys.argv) > 3 else []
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
tr = tempfile.mktemp()
r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(prefix + ['writes 0'] + out + ['calltime 21f65c 0 0 -1']) + '\n',
                   text=True, capture_output=True, env=dict(os.environ, XPTRACE_CALLSP='fffffb00', **({'XPTRACE_CALLNOIRQ': '1'} if os.environ.get('NOIRQ') else {})))
os.remove(tr)
steps = [(int(a, 16), int(b)) for _, a, b in (l.split() for l in r.stdout.splitlines() if l.startswith('TS '))]
tot = sum(s for _, s in steps)


def kind(pc):
    if pc in (0x21f5a4, 0x21f5a6, 0x21f5a8, 0x21f62a, 0x21f62c, 0x21f62e, 0x21f630, 0x21f632):
        return '枠のループ (頭と次へ)'
    if 0x21f588 <= pc < 0x21f65c or 0x2de700 <= pc < 0x2de800:
        return '枠の処理のつなぎ'
    if 0x21f65c <= pc < 0x21f68e or 0x21f754 <= pc < 0x21f818:
        return '1 巡の枠と区分のタイマー'
    if 0x21f68e <= pc < 0x21f754:
        return 'ボイスのループ'
    if 0x21f118 <= pc < 0x21f270:
        return 'ボイスの処理のつなぎ'
    if 0x780 <= pc < 0x860 or 0x2de600 <= pc < 0x2de700 or 0xfffff300 <= pc < 0xfffff500:
        return '状態の写し'
    if pc < 0x20000:
        return '内蔵 ROM の計算'
    return f'そのほか {LD.func_of(pc) or pc:06x}'


k = collections.Counter()
for pc, s in steps:
    k[kind(pc)] += s
print(f'{sec} 秒の時点の 1 巡: {tot} ステート = {tot / 28224:.2f} ms、{len(steps)} 命令')
for n, s in k.most_common(25):
    print(f'  {n:28s} {s:8d}  {s / tot * 100:5.1f} %')
ent = collections.Counter(pc for pc, _ in steps)
print(f'枠の頭 0x21f5a4 を通った回数 {ent[0x21f5a4]}、処理した枠 {ent[0x21f5aa]}、ボイスの頭 0x21f6a8 {ent[0x21f6a8]}、鳴っているボイス (0x21f118) {ent[0x21f118]}')

if os.environ.get('COPYDETAIL'):
    # 2026-12-18: 写しの中身を分ける (部分コピーの本体 / 内蔵 ROM の写しの入口ごと / 内蔵 RAM の写し) と、呼ばれた回数
    d = collections.Counter()
    for pc, s in steps:
        if 0x2de600 <= pc < 0x2de700:
            d['部分コピーの本体 0x2de600'] += s
        elif 0x780 <= pc < 0x860:
            d['内蔵 ROM の写し 0x780-0x860'] += s
        elif 0xfffff300 <= pc < 0xfffff500:
            d['内蔵 RAM の写し'] += s
    for n, s in d.most_common():
        print(f'  {n:28s} {s:8d}  {s / tot * 100:5.1f} %')
    print(f'部分コピーに入った回数 {ent[0x2de600]}、内蔵 ROM の写しの rts の数 {sum(ent[a] for a in range(0x780, 0x860, 2) if False)}')
    heads = collections.Counter()
    prev = 0
    for pc, _ in steps:
        if 0x780 <= pc < 0x860 and not 0x780 <= prev < 0x860:
            heads[pc] += 1
        prev = pc
    print('内蔵 ROM の写しへの入口:', ', '.join(f'{a:x}×{n}' for a, n in sorted(heads.items())))
    callers = collections.Counter()
    prev = 0
    for pc, _ in steps:
        if (0x780 <= pc < 0x860 or 0xfffff300 <= pc < 0xfffff500) and not (0x780 <= prev < 0x860 or 0xfffff300 <= prev < 0xfffff500 or 0x2de600 <= prev < 0x2de700):
            callers[prev] += 1
        prev = pc
    print('部分コピー以外から写しを呼んだ所:', ', '.join(f'{a:x}×{n}' for a, n in callers.most_common(10)))

if os.environ.get('ROMDETAIL'):
    # 2026-12-18: 内蔵 ROM の時間を関数ごとに (funcmap.json の関数の頭で区切る、自分の分だけ) と、命令ごとの上位
    import bisect
    import json
    fm = json.load(open(HERE.parents[1] / 'analysis' / 'funcmap.json'))['functions']
    heads = sorted(int(f['addr'], 16) for f in fm if int(f['addr'], 16) < 0x20000)
    fs, fn, ins = collections.Counter(), collections.Counter(), collections.Counter()
    prev = None
    for pc, s in steps:
        if pc >= 0x20000:
            prev = None
            continue
        h = heads[bisect.bisect_right(heads, pc) - 1]
        fs[h] += s
        ins[pc] += s
        if pc == h:
            fn[h] += 1
        prev = h
    rom = sum(fs.values())
    print(f'内蔵 ROM の計 {rom} ステート')
    for h, s in fs.most_common(30):
        print(f'  関数 {h:05x}  {s:7d}  {s / rom * 100:5.1f} %  入った回数 {fn[h]}')
    print('命令ごとの上位:')
    for pc, s in ins.most_common(40):
        print(f'  {pc:05x} {s:6d}')

if os.environ.get('ROMSTALL'):
    # 2026-12-18: 内蔵 ROM の計算 (写し 0x780-0x860 を除く) を「1 命令 1 ステート」と「それを超えた分」に分け、超えた分を命令の種類と読み書き先で集計
    import sh2dis as SD
    boot = open(HERE.parents[2] / 'local' / 'rom' / 'stock' / 'sc8850_boot.bin', 'rb').read()
    n = s_all = 0
    ex = collections.Counter()
    exm = collections.Counter()
    for pc, s in steps:
        if pc >= 0x20000 or 0x780 <= pc < 0x860:
            continue
        n += 1
        s_all += s
        txt = SD.decode(boot, pc, 0)[0]
        op = txt.split()[0] if txt else '?'
        ex[op] += s - 1
        if '@' in txt:
            exm[txt.split()[0] + (' 書き' if txt.split(',')[-1].strip().startswith('@') else ' 読み')] += s - 1
    print(f'内蔵 ROM の計算 (写しを除く): {n} 命令、{s_all} ステート、超えた分 {s_all - n} ({(s_all - n) / s_all * 100:.1f} %)')
    for op, s in ex.most_common(15):
        print(f'  {op:10s} {s:7d}')
    print('メモリーの命令 (読み / 書き):', ', '.join(f'{k} {v}' for k, v in exm.most_common(10)))

if os.environ.get('PCDETAIL'):
    # 2026-12-18: フラッシュ (0x200000 以上) の命令ごとのステートと通った回数を、番地の順に (PCDETAIL=lo-hi、16 進)
    lo, hi = (int(x, 16) for x in os.environ['PCDETAIL'].split('-'))
    ps, pn = collections.Counter(), collections.Counter()
    for pc, s in steps:
        if lo <= pc < hi:
            ps[pc] += s
            pn[pc] += 1
    print(f'{lo:x}-{hi:x}: {sum(ps.values())} ステート')
    for pc in sorted(ps):
        print(f'  {pc:06x} {pn[pc]:5d} 回 {ps[pc]:6d}')
