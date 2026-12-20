#!/usr/bin/env python3
"""SH を速くする当て物 (xptrace の 'progpatch' の行) を、エミュで確かめて測る:
  1. 同じ結果か: 複数パートの短いフレーズ (音色、ドラム、ベンド、モジュレーション、ノート・オフ) で、元のファームと同じ
     XP のレジスターへの書き込み (同じ値を同じ順で。時刻は早まってよい) になり、CPU の例外が起きないこと。
  2. デモ曲を鳴らしている間の、SERV のボイスの見回りの間隔 (公称 10 ms) と、試しのノート・オンの遅れ。

    local/venv/bin/python tools/custom/sc8850_speedtest.py PATCH.txt [--songs 0 2] [--skip-equiv]
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_latency as LT  # noqa: E402

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
SMF = os.path.join(ROOT, 'local', 'rom', 'unpacked', 'smf')
# フレーズは 3200 でなく 3360 サンプル (10.5 ms) 目から始める: こうすると後の事象はどれも、10 ms のボイスの見回りの境から
# SERV の 1 刻みの半分 (5 ms) ずれる。SERV が速くても遅くても、その書き込みと PRON の書き込みの順が入れ替わったり、
# ノートに当たるボイスが変わったりしない (ノート・オンと同じ刻みで終わるリリースは、マイクロ秒で決まる競争になる)。
EQUIV = ['writes 1', 'midi c0 30', 'midi c1 00', 'midi c2 51', 'midi c3 18', 'midi c9 00', 'wait 3360',
         'midi 90 3c 7f', 'midi 91 40 64', 'midi 92 48 50', 'midi 93 30 60', 'midi 99 24 7f', 'midi 99 2a 7f',
         'wait 16000', 'midi e0 00 50', 'midi b0 01 7f', 'midi b2 01 40', 'midi b3 07 30', 'midi 99 26 70',
         'wait 32000', 'midi 80 3c 00', 'midi 81 40 00', 'midi 82 48 00', 'midi 93 37 60', 'wait 16000',
         'midi 83 30 00', 'midi 83 37 00', 'wait 64000']


def trace(pre):
    tmp = tempfile.mkdtemp()
    tr = os.path.join(tmp, 't')
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(pre + EQUIV) + '\n', text=True,
                       capture_output=True, env=dict(os.environ, XPTRACE_EXC='1'))
    lines = [x.split(None, 1)[1] for x in open(tr).read().splitlines()]
    return lines, [x for x in p.stderr.splitlines() if x.startswith('X ')]


def equivalent(patch):
    with ThreadPoolExecutor(2) as ex:
        (a, _), (b, exc) = ex.map(trace, [[], patch])
    return a == b and not exc, len(a), exc


def measure(args):
    patch, song = args
    lines, probes = LT.merge(S.script(song, tail=0.5).lines[1:], 0.25)
    ons, serv = LT.run(lines, patch)
    t = np.array(probes) + LT.BOOT
    lat = np.array([(ons[np.searchsorted(ons, x)] - x) if np.searchsorted(ons, x) < len(ons) else np.nan for x in t]) / 32
    d = np.diff(serv[serv > LT.BOOT]) / 32
    return np.percentile(d, [50, 90]).tolist() + [d.max(), np.nanmedian(lat), np.nanmax(lat), int(np.isnan(lat).sum())]


def songs(ids):
    names = sorted(os.listdir(SMF))
    return [os.path.join(SMF, next(n for n in names if n.startswith(f'{i:02d}_'))) for i in ids]


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('patch', nargs='?')
    ap.add_argument('--songs', type=int, nargs='+', default=[0, 2])
    ap.add_argument('--skip-equiv', action='store_true')
    a = ap.parse_args()
    patch = open(a.patch).read().splitlines() if a.patch else []
    if patch and not a.skip_equiv:
        ok, n, exc = equivalent(patch)
        print(f'同じ結果か: {"OK" if ok else "違う"} ({n} 回の書き込み){" 例外 " + str(exc[:3]) if exc else ""}')
        if not ok:
            sys.exit(1)
    jobs = [(p, s) for s in songs(a.songs) for p in ([[], patch] if patch else [[]])]
    with ThreadPoolExecutor(len(jobs)) as ex:
        res = list(ex.map(measure, jobs))
    for (p, s), r in zip(jobs, res):
        print(f'{os.path.basename(s)[:22]:22s} {"当てた版" if p else "元の版  "}  SERV ms 中央値 {r[0]:5.1f}  90% {r[1]:5.1f}  '
              f'最大 {r[2]:5.1f}   ノート・オン ms 中央値 {r[3]:4.1f} 最大 {r[4]:5.1f} 落ち {r[5]}')
