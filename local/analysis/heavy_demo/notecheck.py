#!/usr/bin/env python3
"""曲の全ノートの発音の条件を 1 音ずつ洗い出す (エミュ、2026-12-19)。

送った MIDI のノート・オン / オフ と、音の構造体への書き込み (tools/firmware/sc8850_lostnotes.py と同じ記録) を突き合わせ、
ノート・オンごとに次を出す:
  割り当ての遅れ (ASGN が音の構造体を作るまで)、キー・オンの遅れ (PRON がキー・オンの印を消すまで)、
  割り当てなし (構造体が作られない)、鳴らず (作られたがキー・オンされずに止められた)、
  早切れ (ノート・オフより前に止められた = 奪い取り)、離鍵の遅れ (ノート・オフから状態 2 になるまで)

    local/venv/bin/python local/analysis/heavy_demo/notecheck.py 曲.mid [--image 像.bin] [--sections 1.125,13.125,...] [--csv 出力.csv]

時刻はすべて台本の頭からの秒 (MIDI を送った時刻と同じ物差し)。
"""
import argparse
import collections
import csv
import os
import sys

import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
for p in ('tools', 'tools/firmware', 'tools/common'):
    sys.path.insert(0, os.path.join(ROOT, p))
import toolpath  # noqa: E402,F401
import smf_to_xptrace as S  # noqa: E402
import xp_probe as X  # noqa: E402
import sc8850_lostnotes as L  # noqa: E402

SR = 32000
MSGLEN = {0x80: 3, 0x90: 3, 0xa0: 3, 0xb0: 3, 0xc0: 2, 0xd0: 2, 0xe0: 3}


def midi_notes(smf):
    """台本からノートの一覧: dict(part, key, on, off)。part は 'A01' の形 (ポート + ch + 1)。"""
    t, out, held = 0, [], {}
    for line in S.script(smf, tail=1.0).lines:
        tk = line.split()
        if tk[0] == 'wait':
            t += int(tk[1])
            continue
        if tk[0] not in ('midi', 'midip'):
            continue
        port = int(tk[1]) if tk[0] == 'midip' else 0
        bs = [int(x, 16) for x in (tk[2:] if tk[0] == 'midip' else tk[1:])]
        i, rs = 0, 0
        while i < len(bs):
            if bs[i] == 0xf0:
                j = bs.index(0xf7, i) if 0xf7 in bs[i:] else len(bs) - 1
                i = j + 1
                continue
            if bs[i] & 0x80:
                rs = bs[i]
                i += 1
            n = MSGLEN.get(rs & 0xf0, 1) - 1
            d = bs[i:i + n]
            i += n
            kind, ch = rs & 0xf0, rs & 0x0f
            if kind not in (0x80, 0x90) or len(d) < 2:
                continue
            part = 'ABCD'[port] + f'{ch + 1:02d}'
            k = (part, d[0])
            if kind == 0x90 and d[1] > 0:
                if k in held:                       # 同じ鍵の重ね打ち: 前を閉じる
                    held.pop(k)['off'] = t / SR
                nn = dict(part=part, key=d[0], on=t / SR, off=None, vel=d[1])
                held[k] = nn
                out.append(nn)
            elif k in held:
                held.pop(k)['off'] = t / SR
    return out


def check(smf, image=None):
    roms = X.ROMS
    if image:
        import sc8850_bench as B
        roms = B.emu_roms(image)
    W = L.record(smf, roms)
    ns, keypc = L.notes(W)
    if os.environ.get('NOTECHECK_RAW'):                 # 生の記録 (音の構造体ごと) を残す
        import json
        json.dump(dict(keypc=keypc, ns=ns), open(os.environ['NOTECHECK_RAW'], 'w'))
    # lostnotes の時刻は「起動から − 10 秒」= 台本の頭から
    mid = midi_notes(smf)
    bykey = collections.defaultdict(list)
    for m in mid:
        bykey[(m['part'], m['key'])].append(m)
    for v in bykey.values():
        v.sort(key=lambda m: m['on'])
    used = set()
    for n in sorted(ns, key=lambda n: n['t']):
        p = L.part(n['slot'])
        cand = [m for m in bykey.get((p, n['key']), []) if m['on'] <= n['t'] + 1e-4]
        # 割り当てより前の、いちばん新しいまだ付いていないノート。古い方から結ぶと、落ちたノート (割り当てなし) の後の
        # 割り当てが古いノートに付き、見かけの遅れが秒単位になる (2026-12-19 に 0173 で起きた)。同じ鍵の次のノートより長い遅れは数えられない
        m = next((m for m in reversed(cand) if id(m) not in used), None)
        if m is None:
            continue
        used.add(id(m))
        m['alloc'], m['keyed'], m['rel'], m['free'] = n['t'], n['keyed'], n['rel'], n['free']
    global OCC
    al = np.array([n['t'] for n in ns]); fr = np.array([n['free'] if n['free'] is not None else 1e9 for n in ns])
    OCC = (al, fr)
    return mid, keypc


OCC = None


def occupancy(lo, hi):
    """区間の、生きている音の構造体の数 (中央 / 最大、10 ms ごと)"""
    al, fr = OCC
    ts = np.arange(lo, hi, 0.01)
    occ = np.array([((al <= t) & (fr > t)).sum() for t in ts])
    return int(np.median(occ)), int(occ.max())


def summary(mid, lo, hi, label):
    sel = [m for m in mid if lo <= m['on'] < hi]
    if not sel:
        return
    noal = [m for m in sel if 'alloc' not in m]
    al = [m for m in sel if 'alloc' in m]
    lost = [m for m in al if m['keyed'] is None]
    k = np.array([(m['keyed'] - m['on']) * 1000 for m in al if m['keyed'] is not None])
    a = np.array([(m['alloc'] - m['on']) * 1000 for m in al])
    cut = [m for m in al if m['free'] is not None and m['off'] is not None and m['free'] < m['off'] - 1e-4]
    rl = np.array([(m['rel'] - m['off']) * 1000 for m in al if m['rel'] is not None and m['off'] is not None])
    q = lambda x, p: np.percentile(x, p) if len(x) else float('nan')
    print(f'{label:16s} ノート {len(sel):5d}  割り当てなし {len(noal):4d}  鳴らず {len(lost):4d}  早切れ {len(cut):4d}  '
          f'キー・オンの遅れ 中央 {q(k, 50):6.1f} 90% {q(k, 90):6.1f} 99% {q(k, 99):6.1f} 最大 {k.max() if len(k) else float("nan"):6.1f}  '
          f'(割り当て 中央 {q(a, 50):5.1f})  離鍵の遅れ 中央 {q(rl, 50):6.1f} 99% {q(rl, 99):6.1f} ms'
          + (f'  同時 {occupancy(lo, hi)[0]}/{occupancy(lo, hi)[1]}' if OCC is not None and hi < 1e8 else ''))


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('smf')
    ap.add_argument('--image')
    ap.add_argument('--sections', help='区間の境 (秒、, 区切り)')
    ap.add_argument('--names', help='区間の名前 (, 区切り)')
    ap.add_argument('--csv')
    a = ap.parse_args()
    mid, keypc = check(a.smf, a.image)
    print(f'{os.path.basename(a.image) if a.image else "純正"}: ノート {len(mid)}、PRON の印の PC 0x{keypc}')
    edges = [float(x) for x in a.sections.split(',')] if a.sections else [0, 1e9]
    names = a.names.split(',') if a.names else [f'{lo:.1f}-' for lo in edges[:-1]]
    for (lo, hi), nm in zip(zip(edges, edges[1:]), names):
        summary(mid, lo, hi, nm)
        groups = collections.defaultdict(list)
        for m in mid:
            if lo <= m['on'] < hi:
                groups[m['part']].append(m)
    print('-- パートごと (全体)')
    for p in sorted({m['part'] for m in mid}):
        summary([m for m in mid if m['part'] == p], 0, 1e9, '  ' + p)
    if a.csv:
        with open(a.csv, 'w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['part', 'key', 'vel', 'on', 'off', 'alloc', 'keyed', 'rel', 'free'])
            for m in mid:
                w.writerow([m['part'], m['key'], m['vel'], m['on'], m['off'], m.get('alloc'), m.get('keyed'), m.get('rel'), m.get('free')])
