#!/usr/bin/env python3
"""枠のループ (0x21f588) と 1 巡 (0x21f65c) を、曲の同じ時点の状態から 1 回だけ呼び、DRAM と XP への書き込みを新旧で比べる。
処理の時刻で値が変わる分 (待ちだけでも変わる) を除くため、割り込みを止めた形で呼ぶ: 枠のループの ldc を素通りさせる (progpatch) のではなく、
書き込みの (番地, 値) の多重集合で比べ、割り込みの処理の書き込み (スタック外の 0x1050000 以上など) も並べて出す。

    SC8850_ROMS=<0158 の組> local/venv/bin/python local/analysis/serv_room/slotequiv.py SONG.mid 秒... -- PATCH.txt
"""
import collections
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
for p in ('tools', 'tools/common', 'tools/firmware'):
    sys.path.insert(0, str(HERE.parents[2] / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402

args = sys.argv[1:]
cut = args.index('--')
smf, secs, patch = args[0], [float(x) for x in args[1:cut]], [l for l in open(args[cut + 1]).read().splitlines() if l.strip()]
# progpatch は台本のどこにあっても起動の前に当たる。呼ぶ直前に当てるため pokeram (フラッシュの番地 0x200000 + 位置) に直す
patch = [('pokeram %x ' % (0x200000 + int(l.split()[1], 16))) + ' '.join(l.split()[2:]) if l.startswith('progpatch ') else l for l in patch]


def run(sec, pre, fn):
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
    # progpatch は曲の後 (呼ぶ直前) に当てる: そこまでの実行は新旧で同じになる
    # COMMON=<ファイル>: 新旧どちらにも、呼ぶ直前に入れる行 (2026-12-18: パートのタイマーを動いている状態にする pokeram など)
    common = [l for l in open(os.environ['COMMON']).read().splitlines() if l.strip()] if os.environ.get('COMMON') else []
    lines = ['writes 0'] + out + common + pre + ['writerange 1000000 107e000', f'calltime {fn} 0 0 -1', 'writerange 0 0']
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'], input='\n'.join(l for l in lines if l != 'marker') + '\n', text=True,
                       capture_output=True, env=dict(os.environ, XPTRACE_CALLSP='fffffb00', XPTRACE_WRITEPC='0 0', XPTRACE_CALLNOIRQ='1'))
    ts = [l for l in r.stdout.splitlines() if l.startswith('TS ')]
    n_ts = len(ts)
    # calltime の間の書き込みだけ: 'W' の時刻は calltime で巻き戻るので、最後の n 行の中から PC で選ぶ
    w = [l.split() for l in r.stderr.splitlines() if l.startswith('W ')]
    return w, n_ts, sum(int(x.split()[2]) for x in ts)


for fn in ('21f588', '21f65c'):
    for sec in secs:
        wa, na, sa = run(sec, [], fn)
        wb, nb, sb = run(sec, patch, fn)
        # 曲の間の書き込みは同じなので、共通の頭を除いた残り (= calltime の間) を比べる
        k = 0   # 記録は calltime の間だけ
        def final(w):   # バイトごとに最後に書かれた値 (スタックの番地は除く)
            m = {}
            for x in w:
                ad, wd, v = int(x[2], 16), int(x[3]), int(x[4], 16)
                for i in range(wd):
                    m[ad + i] = (v >> (8 * (wd - 1 - i))) & 0xff
            return m
        fa, fb = final(wa[k:]), final(wb[k:])
        diff = sorted(ad for ad in set(fa) | set(fb) if fa.get(ad) != fb.get(ad))
        only_a = [ad for ad in diff if ad not in fb]
        both = [ad for ad in diff if ad in fa and ad in fb]
        only_b = [ad for ad in diff if ad not in fa]
        print(f'{fn} {sec} 秒: 元 {sa} ステート / 新 {sb} ステート ({(sb - sa) / sa * 100:+.1f} %)、書いたバイト 元 {len(fa)} / 新 {len(fb)}、'
              f'値が違う {len(both)}、元だけが書いた {len(only_a)} (そのうち 0 を書いた {sum(1 for ad in only_a if fa[ad] == 0)})、新だけが書いた {len(only_b)}')
        if both or only_b:
            print('   違う', [(hex(ad), fa.get(ad), fb.get(ad)) for ad in (both + only_b)[:8]])
        if only_a:
            print('   元だけ (ボイスの +2 なら 0x1e4 おき)', [hex(ad) for ad in only_a[:6]])
