#!/usr/bin/env python3
"""run8850.py の出力を集計する: 塊の時刻から最後のキー・オン (0x3900 の後ろの組、PC 0xef18-0xef5f) までの
XP への書き込みを、種類・チップ・幅で数える。窓を取った回 (--win) なら CPU の起きている時間と XP の読み出しも。

    local/venv/bin/python local/analysis/xp6_noteon_cost/ana8850.py OUT
"""
import collections, sys

SR, MHZ = 32000, 28.224


def load(out):
    t0 = t1 = None
    code, reads, hist = 0, collections.Counter(), collections.Counter()
    for line in open(out):
        p = line.split()
        if line.startswith('# ') and p[2] == 'mark':
            if p[3] == 'burst':
                t0 = int(p[1])
            elif p[3] == 'end':
                t1 = int(p[1])
        elif p[0] == 'Q':
            hist[int(p[1], 16)] += int(p[4])
        elif p[0] == 'QS':
            code = (int(p[1]), int(p[2]))
        elif p[0] == 'P':
            reads[(int(p[1], 16), int(p[2], 16))] += int(p[3])
    ws = []
    for line in open(out + '.w'):
        p = line.split()
        if p[0] != 'W':
            continue
        t = int(p[1])
        if t >= t0:
            ws.append((t, int(p[2], 16), int(p[3]), int(p[5], 16), int(p[6], 16)))
    return t0, t1, code, reads, ws, hist


def kind(a, pc):
    off = a & 0x3fff
    if 0x3900 <= off < 0x3908:
        return 'mask_pre' if 0xefc0 <= pc < 0xf020 else 'mask_on' if 0xef00 <= pc < 0xef60 else 'mask_other'
    if 0xf048 <= pc < 0xf300:
        return 'voice'
    return 'other'


def main():
    out = sys.argv[1]
    t0, t1, code, reads, ws, hist = load(out)
    on = [w for w in ws if w[0] < t0 + SR // 2 and kind(w[1], w[3]) == 'mask_on']
    tl = on[-1][0] if on else t0
    win = [w for w in ws if w[0] <= tl]
    c = collections.Counter()
    for t, a, wd, pc, pr in win:
        chip = 'XP1' if a & 0x80000 else 'XP0'
        c[(kind(a, pc), chip, wd)] += 1
    print(f'{out}: 最後のキー・オン {(tl - t0) / SR * 1000:.2f} ms 後')
    for k in sorted(c):
        print(f'  {k[0]:10s} {k[1]} 幅 {k[2]}: {c[k]}')
    voices = len({(w[1] & 0x80000, (w[1] & 0xff) // 4) for w in win if kind(w[1], w[3]) == 'voice' and (w[1] & 0x3fff) >= 0x0000 and (w[1] & 0x3fff) < 0x3000})
    print(f'  鳴らしたボイス {voices}')
    if t1:
        rd = collections.Counter()
        for (a, pc), n in reads.items():
            rd['XP1' if a & 0x80000 else 'XP0', a & 0x3f00] += n
        aw, sl = code
        print(f'  窓 {(t1 - t0) / SR * 1000:.1f} ms: 起きている {aw * 97 / MHZ / 1000:.2f} ms ({aw / (aw + sl) * 100:.0f} %)'
              f'  XP の読み出し {dict(rd)}')
        tot = sum(hist.values())
        xpw = sum(n for pc, n in hist.items() if 0xef00 <= pc < 0xf300)
        print(f'  標本 {tot}: XP に書く部分 (PC 0xef00-0xf2ff) {xpw} = {xpw / tot * 100:.1f} %')
        for pc, n in hist.most_common(12):
            print(f'    {pc:8x} {n}')


if __name__ == '__main__':
    main()
