#!/usr/bin/env python3
"""DAM-G70 の曲 (FF 21 でポートをまとめた SMF) を全部読み、03-SC-R5 で分かった動作に当たる曲を数える。

    local/venv/bin/python local/analysis/dam_spec_r5/corpus.py 曲のフォルダー [--out 結果.json]

数えるもの: GS の DT1 の番地 (40 4x 19・40 4x 01 など)、システム・モードの値、CC71〜74 が 40 以外になる曲、
同じポートで MAP2 にした 2 パートが別の番号を選ぶ曲、ドラムのパートでバンク下 02 の番号 53。
"""
import collections
import json
import os
import struct
import sys
from multiprocessing import Pool


def events(path):
    """(tick, ポート, バイト列) を返す。SysEx は F0 から"""
    d = open(path, 'rb').read()
    if d[:4] != b'MThd':
        return []
    ntr = struct.unpack('>H', d[10:12])[0]
    pos, out = 14, []
    for _ in range(ntr):
        if d[pos:pos + 4] != b'MTrk':
            break
        ln = struct.unpack('>I', d[pos + 4:pos + 8])[0]
        p, end, t, port, rs = pos + 8, pos + 8 + ln, 0, 0, 0
        while p < end:
            v = 0
            while True:
                b = d[p]; p += 1
                v = (v << 7) | (b & 0x7f)
                if b < 0x80:
                    break
            t += v
            s = d[p]
            if s == 0xff:
                ty = d[p + 1]; p += 2
                n = 0
                while True:
                    b = d[p]; p += 1
                    n = (n << 7) | (b & 0x7f)
                    if b < 0x80:
                        break
                if ty == 0x21 and n == 1:
                    port = d[p]
                p += n
            elif s in (0xf0, 0xf7):
                p += 1
                n = 0
                while True:
                    b = d[p]; p += 1
                    n = (n << 7) | (b & 0x7f)
                    if b < 0x80:
                        break
                out.append((t, port, b'\xf0' + d[p:p + n]))
                p += n
            else:
                if s & 0x80:
                    rs = s; p += 1
                k = 1 if (rs & 0xf0) in (0xc0, 0xd0) else 2
                out.append((t, port, bytes([rs]) + d[p:p + k]))
                p += k
        pos = end
    out.sort(key=lambda e: e[0])
    return out


def scan(path):
    try:
        ev = events(path)
    except Exception:
        return None
    r = {'addr': collections.Counter(), 'cc7xd': collections.Counter(), 'cc1f': collections.Counter(), 'mode': [], 'cc7x': 0, 'map2_conflict': 0, 'l2p53': 0, 'tm0': 0}
    rhythm = {}                 # (ポート, パート 0〜15) → マップ
    bank = collections.defaultdict(lambda: [0, 0])
    map2pc = collections.defaultdict(dict)   # ポート → {パート: 番号}
    for t, port, b in ev:
        if b[0] == 0xf0:
            if len(b) >= 9 and b[1] == 0x41 and b[3] == 0x42 and b[4] == 0x12:
                a = b[5:8]
                data = b[8:-2] if b[-1] == 0xf7 else b[8:-1]
                if a == b'\x00\x00\x7f':
                    r['mode'].append(data[:1].hex())
                    rhythm = {k: v for k, v in rhythm.items() if False}
                elif a == b'\x40\x00\x7f':
                    rhythm = {}
                if a[0] == 0x40 and a[1] & 0xf0 in (0x10, 0x20, 0x40):
                    key = f'40 {a[1] >> 4:x}x {a[2]:02x}'
                    r['addr'][key] += 1
                    blk = a[1] & 0x0f
                    part = 9 if blk == 0 else (blk - 1 if blk < 10 else blk)
                    if a[1] >> 4 == 1 and a[2] == 0x15 and data:
                        rhythm[(port, part)] = data[0]
                    if (a[1] >> 4 == 1 and a[2] in (0x1f, 0x20) or a[1] >> 4 == 2) and data:
                        r['cc1f'][f'{a[1] >> 4}x {a[2]:02x}={data[0]:02x}'] += 1
                    if a[1] >> 4 == 4 and a[2] == 0x01:
                        r['tm0'] += 1
                elif a[0] == 0x40:
                    r['addr'][f'40 {a[1]:02x} xx'] += 1
            continue
        st, ch = b[0] & 0xf0, b[0] & 0x0f
        mp = rhythm.get((port, ch), 1 if ch == 9 else 0)
        if st == 0xb0:
            if b[1] in (71, 72, 73, 74) and b[2] != 0x40:
                r['cc7x'] += 1
                r['cc7xd'][f'CC{b[1]} {"頭" if t < 1440 else "曲中"}'] += 1
            elif b[1] == 0:
                bank[(port, ch)][0] = b[2]
            elif b[1] == 32:
                bank[(port, ch)][1] = b[2]
        elif st == 0xc0 and mp:
            if mp == 2:
                m = map2pc[port]
                m[ch] = b[1]
                if len(set(m.values())) > 1:
                    r['map2_conflict'] += 1
            if bank[(port, ch)][1] == 2 and b[1] == 53:
                r['l2p53'] += 1
    return os.path.basename(path), r


if __name__ == '__main__':
    root = sys.argv[1]
    outp = sys.argv[sys.argv.index('--out') + 1] if '--out' in sys.argv else None
    files = [os.path.join(d, f) for d, _, fs in os.walk(root) for f in fs if f.lower().endswith('.mid')]
    tot = collections.Counter()
    songs = collections.Counter()
    modes = collections.Counter()
    ex = collections.defaultdict(list)
    n = 0
    with Pool(8) as pool:
        for res in pool.imap_unordered(scan, files, chunksize=64):
            if not res:
                continue
            n += 1
            name, r = res
            tot.update(r['addr'])
            for k in r['cc7xd']:
                songs['cc7xd ' + k] += 1
            for k in r['cc1f']:
                songs['cc1f ' + k] += 1
            for k in r['addr']:
                songs[k] += 1
            modes[' '.join(r['mode']) or 'なし'] += 1
            for k in ('cc7x', 'map2_conflict', 'l2p53', 'tm0'):
                if r[k]:
                    songs[k] += 1
                    if len(ex[k]) < 5:
                        ex[k].append(name)
    print('曲数', n)
    print('システム・モードの値 (曲ごとの並び):', modes.most_common(8))
    for k in ('cc7x', 'map2_conflict', 'l2p53', 'tm0'):
        print(k, songs[k], '曲', ex[k])
    print('CC71〜74 が 40 以外 (曲数):', sorted((k[6:], c) for k, c in songs.items() if k.startswith('cc7xd')))
    print('40 1x 1F・20 と 40 2x の値 (曲数):', sorted(((k[5:], c) for k, c in songs.items() if k.startswith('cc1f ')), key=lambda x: -x[1])[:30])
    print('番地 (曲数 / 回数):')
    for k, c in sorted(songs.items(), key=lambda x: -x[1]):
        if k.startswith('40'):
            print(f'  {k}  {c} / {tot[k]}')
    if outp:
        json.dump({'songs': n, 'count': songs, 'total': tot, 'modes': modes, 'examples': ex}, open(outp, 'w'), ensure_ascii=False, indent=1)
