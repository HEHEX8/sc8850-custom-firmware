#!/usr/bin/env python3
"""鳴らずに消えた音を数える (エミュ、2026-10-22)。曲を流しながら音の構造体 (36 B、0x1039xxx) への書き込みを記録し、割り当てた音ごとに
PRON がキー・オンの印 (+32 = 0) を書いたかを見る。書かないまま止められた (+24 = 0、0x66e6) 音が「鳴らず」。

    local/venv/bin/python tools/firmware/sc8850_lostnotes.py SONG.mid [--image IMAGE.bin] [--bar-start 1.3 --bar 2.4]

音の構造体: +12 所有スロット / +24 状態 (1 新、2 離鍵、0 解放) / +30 鍵 / +31 強さ / +32 キー・オン待ち (割り当て 0x6564 で 1、PRON が 0)。
PRON の PC は版で違う (純正 0x20710c、Build 0115 は内蔵 RAM 0xfffff5d4) ので、+32 に 0 を最も多く書く PC を使う。
スロットは A10, A01..A09, A11..A16, B10, B01.. の順 (0x103b674 から 0x450 B ずつ)。--bar を与えると小節ごとにも数える。
"""
import argparse
import collections
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import smf_to_xptrace as S  # noqa: E402
import xp_probe as X  # noqa: E402

SR, BOOT = 32000, 10.0
POOL = (0x1038000, 0x103b600)       # 音の構造体の置き場を含む範囲
SLOT0, SLOTSZ = 0x103b674, 0x450
ALLOC_KEY, ALLOC_SLOT, KILL, RELEASE = '658e', '6b7e', '66e6', '7840'


def record(smf, roms):
    lines = S.script(smf, tail=1.0).lines
    p = subprocess.run([X.DRIVER, roms, X.WAVE, '/dev/null'], input='\n'.join(lines) + '\n', text=True, capture_output=True,
                       env=dict(os.environ, XPTRACE_WRITEPC=f'{POOL[0]:x} {POOL[1]:x}'))
    return [l.split() for l in p.stderr.splitlines() if l.startswith('W ')]


def part(slot):
    if slot is None or not 0 <= slot < 64:
        return '?'
    c = slot % 16
    return 'ABCD'[slot // 16] + f'{10 if c == 0 else c if c <= 9 else c + 1:02d}'


def notes(W):
    """割り当てた音ごとの dict (t 秒、key、slot、keyed、rel、free)。"""
    bases = {int(w[2], 16) - 30 for w in W if w[5] == ALLOC_KEY}
    zero32 = collections.Counter(w[5] for w in W if int(w[4], 16) == 0 and int(w[2], 16) - 32 in bases)
    keypc = zero32.most_common(1)[0][0]
    live, done = {}, []
    for w in W:
        a, pc, v, t = int(w[2], 16), w[5], int(w[4], 16), int(w[1]) / SR - BOOT
        b = next((a - o for o in range(36) if a - o in bases), None)
        if b is None:
            continue
        off = a - b
        if off == 30 and pc == ALLOC_KEY:
            if b in live:
                done.append(live.pop(b))
            live[b] = dict(t=t, key=v, slot=None, keyed=None, rel=None, free=None)
        elif b in live:
            n = live[b]
            if off == 12 and pc == ALLOC_SLOT:
                n['slot'] = (v - SLOT0) // SLOTSZ
            elif off == 32 and pc == keypc and v == 0 and n['keyed'] is None:
                n['keyed'] = t
            elif off == 24 and pc == RELEASE and n['rel'] is None:
                n['rel'] = t
            elif off == 24 and pc == KILL:
                n['free'] = t
                done.append(live.pop(b))
    return done + list(live.values()), keypc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('smf')
    ap.add_argument('--image', help='プログラムの像 (既定は純正)')
    ap.add_argument('--bar-start', type=float, default=None, help='1 小節目の頭 (曲の秒、smf_to_xptrace の先頭 0.1 s を含む)')
    ap.add_argument('--bar', type=float, default=None, help='1 小節の秒')
    a = ap.parse_args()
    roms = X.ROMS
    if a.image:
        import sc8850_bench as B
        roms = B.emu_roms(a.image)
    ns, keypc = notes(record(a.smf, roms))
    lost = [n for n in ns if n['keyed'] is None]
    print(f'割り当て {len(ns)}、鳴らず {len(lost)} ({100 * len(lost) / max(1, len(ns)):.1f} %)、PRON の印の PC 0x{keypc}')
    if a.bar:
        tot, ls = collections.Counter(), collections.Counter()
        for n in ns:
            b = int((n['t'] - a.bar_start) // a.bar) + 1
            tot[b] += 1
            ls[b] += n['keyed'] is None
        print('小節ごと (鳴らず / 割り当て): ' + ' '.join(f'{b}:{ls[b]}/{tot[b]}' for b in sorted(tot)))
    allp, lp = collections.Counter(part(n['slot']) for n in ns), collections.Counter(part(n['slot']) for n in lost)
    print('パートごと (鳴らず / 割り当て):')
    for port in 'ABCD':
        print('  ' + ' '.join(f'{p}:{lp[p]}/{allp[p]}' for p in sorted(allp) if p[0] == port))


if __name__ == '__main__':
    main()
