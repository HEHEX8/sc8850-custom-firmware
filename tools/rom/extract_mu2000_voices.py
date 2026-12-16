#!/usr/bin/env python3
"""MU1000/MU2000 の取扱説明書 第 2 巻の XG Voice List (ノーマルボイス、2〜29 ページ) を表に起こす。

    pdftotext -f 1 -l 31 -bbox MU2000J2.pdf bbox.html
    local/venv/bin/python tools/rom/extract_mu2000_voices.py bbox.html local/definitions/xg_voices_mu2000.json

見開き 2 ページ (左に Pgm #、右は続きの列) で 1 枚の表。見出しの 2 行 (MSB と LSB の数字の並び) の x を列にし、
名前の語は列の数字の約 15 pt 左から始まる。行は y で揃え、Pgm # は左ページの番号を使う。
左ページ先頭の 2 列目 (MU100 Native、LSB 0) は別モードの同じ番地なので取らない。
出力: [{msb, lsb, program (1 始まり), name, elements, ext}]。ext は MU80 / MU90 / MU100 / MU128 / MU1000 / basic。
"""
import html
import json
import re
import sys
from collections import defaultdict

W = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>')
EXT = {'†': 'MU100', '††': 'MU128', '†††': 'MU1000', '**': 'MU80', '***': 'MU90'}


def page_words(p):
    return [(float(a), float(b), html.unescape(e)) for a, b, c, d, e in W.findall(p)]


def header(ws):
    """MSB の行と LSB の行 (数字だけの語が 4 つ以上、y が 5〜10 pt 違う) から列 [(x, msb, lsb)] を返す。"""
    lines = defaultdict(list)
    for x, y, t in ws:
        if y < 120:
            lines[round(y)].append((x, t))
    # 1 pt ずれて 2 行に割れた行をまとめる
    for y in sorted(lines):
        if y - 1 in lines:
            lines[y] += lines.pop(y - 1)
    nums = {y: sorted((x, int(t)) for x, t in l if t.isdigit()) for y, l in lines.items()}
    ys = sorted(y for y, l in nums.items() if len(l) >= 4)
    # 見出しの名前の行 ("Other Waves 6" など) にも数字があるので、いちばん下の組を取る
    for a, b in reversed(list(zip(ys, ys[1:]))):
        if 4 <= b - a <= 11 and len(nums[a]) == len(nums[b]):
            return b, [(xb, ma, lb) for (xa, ma), (xb, lb) in zip(nums[a], nums[b])]
    return None, []


def erow(ws):
    """見出しの最後の行 (列ごとの 'E' = エレメント数) の y。行のずれはこの行で測る。"""
    c = defaultdict(int)
    for x, y, t in ws:
        if t == 'E' and y < 130:
            c[round(y)] += 1
    return max(c, key=c.get)


def rows(ws, top, cols, pgm_of_y, skip_native, ymap=lambda y: y):
    out = []
    starts = [x - 17 for x, _, _ in cols]
    cells = defaultdict(list)
    for x, y, t in ws:
        if y <= top + 8 or y > 690:
            continue
        # 左ページの行のうち、左の座標に直した y にいちばん近いもの (3 pt 以内)
        ly = ymap(y)
        ry = min(pgm_of_y, key=lambda k: abs(k - ly))
        if abs(ry - ly) > 3:
            continue
        c = max((i for i, s in enumerate(starts) if s <= x + 0.5), default=None)
        if c is None:
            continue
        cells[(ry, c)].append((x, t))
    for (ry, c), toks in cells.items():
        _, msb, lsb = cols[c]
        if skip_native and c == 1 and lsb == 0:
            continue
        toks = [t for _, t in sorted(toks)]
        ext = 'basic'
        words = []
        for t in toks:
            if t in EXT:
                ext = EXT[t]
            elif t in ('#',):
                continue
            else:
                words.append(t)
        # 印が語に付いていることがある (例: 'GrandP#')
        if not words:
            continue
        if words[-1].isdigit() and len(words) >= 2:
            el = int(words[-1])
            words = words[:-1]
        else:
            el = None
        name = ' '.join(words).rstrip('#').strip()
        if not name or name.isdigit():
            continue
        out.append({'msb': msb, 'lsb': lsb, 'program': pgm_of_y[ry], 'name': name, 'elements': el, 'ext': ext})
    return out


def main():
    pages = open(sys.argv[1]).read().split('<page ')[1:]
    voices = []
    # 見開き: (2,3) (4,5) ... (12,13) が 1〜64、(16,17) ... (26,27) が 65〜128 (MSB 0)。
    # (14,15) と (28,29) は MSB 48 (MU100 Native の別の音色群) と MSB 64 (SFX) で、別に読む
    for left in list(range(2, 13, 2)) + list(range(16, 27, 2)):
        L, R = page_words(pages[left - 1]), page_words(pages[left])
        topL, _ = header(L)
        eL = erow(L)
        pgm_of_y = {}
        for x, y, t in L:
            if 100 <= x <= 120 and t.isdigit() and 1 <= int(t) <= 128 and y > topL + 15:
                pgm_of_y[round(y)] = int(t)
        first = min(pgm_of_y)
        for ws, skip in ((L, True), (R, False)):
            top, cols = header(ws)
            if not cols:
                continue
            if skip:
                # 左ページの名前の列は Pgm # (x 約 110) より右
                cols = [c for c in cols if c[0] > 115]
                voices += rows(ws, top, cols, pgm_of_y, left in (2, 16))
                continue
            # 右ページは最初の行が 'E' の行から左と同じだけ下にあり、行の間隔が少し違う (約 1.4 % 広い)。
            # 間隔の比を、名前の語の y が左の行に最もよく乗るように選ぶ
            y0 = erow(ws) + (first - eL)
            ys = [y for x, y, t in ws if top + 8 < y < 690 and not t.isdigit()]

            def cost(sc):
                return sum(min(3, min(abs(k - (first + (y - y0) / sc)) for k in pgm_of_y)) for y in ys)
            sc = min((0.99 + i * 0.0005 for i in range(81)), key=cost)
            voices += rows(ws, top, cols, pgm_of_y, False, lambda y, sc=sc, y0=y0: first + (y - y0) / sc)
    voices.sort(key=lambda v: (v['msb'], v['lsb'], v['program']))
    seen, uniq = set(), []
    for v in voices:
        k = (v['msb'], v['lsb'], v['program'])
        if k not in seen:
            seen.add(k)
            uniq.append(v)
    json.dump(uniq, open(sys.argv[2], 'w'), ensure_ascii=False, indent=0)
    from collections import Counter
    print(len(uniq), sorted(Counter(v['msb'] for v in uniq).items()), sorted(Counter(v['ext'] for v in uniq).items()))


if __name__ == '__main__':
    main()
