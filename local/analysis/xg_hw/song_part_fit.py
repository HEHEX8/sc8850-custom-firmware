#!/usr/bin/env python3
"""曲のパートの大きさの差 (part_levels.py) から、XG モードの CC7 の倍率 (local/definitions/xg_cc7_scale.json) を詰める (第 112 回)。
音色 1 つずつの測定 (C4 や C3 / C5) では、曲で使う音域・強さ・長さでの差が残った (BAN2 の Synth Bass 2 は A1 で約 4 dB 小さい)。
曲のパートの差 (全体の差を引いた値) を、そのパートの音色の倍率で打ち消す。同じ音色が何曲かにあれば平均。

- パートの音色は頭 SECS 秒で最後に選んだもの。その間に音色を替えたパート、ドラム (ch10、MSB 126 / 127)、MSB が 0 でないパートは使わない
- 1.5 dB 未満はさわらない、±6 dB で止める。CC7 x 倍率が 127 を超える分は効かない (127 で止まる) ので、そのときは効く分だけ
- 倍率 = 今の倍率 x 10^(−差 / 40) (8850 の Volume は 40·log10)

    local/venv/bin/python local/analysis/xg_hw/song_part_fit.py [--dry] 曲 ...      (local/hwtest/xgdata/parts/<曲>/levels.json を使う)
"""
import os
import json
import sys
import numpy as np

R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/local/analysis/xg_hw')
import part_levels as P  # noqa: E402
import song_dual as S  # noqa: E402

SECS, MIN_DB, MAX_DB = 40.0, 1.5, 6.0
TAB = f'{R}/local/definitions/xg_cc7_scale.json'


def part_voices(song):
    """チャンネル → (LSB, PC, 頭で最大の CC7) 。使えないパートは入れない"""
    evs = P.timed(S.song_path(S.SONGS[song][0]))
    st = {}
    for t, b in evs:
        if t > SECS:
            break
        ch, k = b[0] & 15, b[0] & 0xf0
        d = st.setdefault(ch, dict(msb=0, lsb=0, pc=0, pcs=set(), cc7=100, cc7max=0, notes=0))
        if k == 0xb0 and b[1] == 0:
            d['msb'] = b[2]
        elif k == 0xb0 and b[1] == 32:
            d['lsb'] = b[2]
        elif k == 0xb0 and b[1] == 7:
            d['cc7'] = b[2]
        elif k == 0xc0:
            d['pc'] = b[1]
            if d['notes']:
                d['pcs'].add((d['msb'], d['lsb'], b[1]))
        elif k == 0x90 and b[2] > 0:
            d['notes'] += 1
            d['pcs'].add((d['msb'], d['lsb'], d['pc']))
            d['cc7max'] = max(d['cc7max'], d['cc7'])
    out = {}
    for ch, d in st.items():
        if not d['notes'] or ch == 9 or len(d['pcs']) != 1:
            continue
        msb, lsb, pc = next(iter(d['pcs']))
        if msb != 0:
            continue
        out[ch] = (lsb, pc, d['cc7max'])
    return out


if __name__ == '__main__':
    args = [a for a in sys.argv[1:] if a != '--dry']
    tab = json.load(open(TAB))
    want = {}
    for song in args:
        lv = json.load(open(f'{R}/local/hwtest/xgdata/parts/{song}/levels.json'))
        off = lv['all']['sc'] - lv['all']['mu']
        for ch, (lsb, pc, cc7) in part_voices(song).items():
            r = lv.get(str(ch))
            if not r or r['mu'] < -70:
                continue
            want.setdefault(f'{lsb} {pc}', []).append((song, ch + 1, r['sc'] - r['mu'] - off, cc7))
    changed = 0
    for key, rows in sorted(want.items(), key=lambda kv: [int(x) for x in kv[0].split()]):
        d = float(np.mean([r[2] for r in rows]))
        cur = tab['scale'].get(key, 128)
        note = ''
        if abs(d) >= MIN_DB:
            new = cur * 10 ** (-float(np.clip(d, -MAX_DB, MAX_DB)) / 40)
            top = 127 * 128 / max(r[3] for r in rows)          # これより大きい倍率は 127 で止まって効かない
            new = int(round(min(new, max(cur, top), 255)))
            if new != cur:
                note = f'{cur} → {new}'
                changed += 1
                if new == 128:
                    tab['scale'].pop(key, None)
                else:
                    tab['scale'][key] = new
        print(f'{key:7s}', ' '.join(f'{s}:ch{c} {x:+.1f}' for s, c, x, _ in rows), note)
    print(f'音色 {len(want)}、直した {changed}')
    if '--dry' not in sys.argv:
        tab['about'] += ' / 曲のパートの差で詰めた (song_part_fit.py: ' + ', '.join(args) + ')'
        json.dump(tab, open(TAB, 'w'), indent=1)
