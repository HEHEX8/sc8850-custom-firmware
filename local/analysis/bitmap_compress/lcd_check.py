#!/usr/bin/env python3
"""映像入りの SMF をエミュで流し、コマごとに液晶を取り出して、送り手の写し (表示トラックの通を復号の模型に順に通した絵) と比べる。

    local/venv/bin/python local/analysis/bitmap_compress/lcd_check.py SONG_LCD.mid [--from 秒] [--to 秒] [--fps 30] [--start 秒]

比べる相手は 21 を送った時点の絵 (22 は表示しないので途中は数えない)。液晶は 21 の時刻 + 20 ms (送るのは -12〜+8 ms) に取る。前後のコマの写しとも比べ、一番近いものとの違うドット数を出す。
結果: work/lcd_<名前>/ に液晶 (pbm)、diff.npy (コマ, 一番近い写しとの差, どのコマか)、違いの大きいコマを並べた worst.png。
"""
import argparse
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / 'tools'))
sys.path.insert(0, str(HERE.parents[2] / 'tools' / 'common'))
sys.path.insert(0, str(HERE.parents[2] / 'tools' / 'custom'))
import toolpath  # noqa: E402,F401
import smf_to_xptrace as S  # noqa: E402
import xp_probe as X  # noqa: E402
import sc8850_ui as U  # noqa: E402
import sc8850_bitmapfx as FX  # noqa: E402

SR = 32000
LEAD = 0.1          # smf_to_xptrace.script は曲の前に 0.1 秒待つ


def shadow_frames(evs):
    """表示トラックの通 [(秒, バイト)] → 通を送った後の写しの列 [(秒, 160x64 の絵)]"""
    buf, out = bytes(FX.ROW * FX.ROWS), []
    for s, m in evs:
        buf = FX.apply(buf, m)
        out.append((s, np.array([FX.row_dots(buf, y) for y in range(FX.ROWS)], bool)))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('smf')
    ap.add_argument('--from', dest='t0', type=float, default=0)
    ap.add_argument('--to', dest='t1', type=float, default=1e9)
    ap.add_argument('--win', type=int, default=12, help='何個前の 21 の絵まで比べるか (受信の列の遅れ)')
    ap.add_argument('--snap', type=float, default=0.020, help='コマの時刻からの液晶を取る遅れ (秒)')
    ap.add_argument('--reuse', action='store_true', help='エミュを走らせず、前に取り出した液晶 (pbm) で比べ直す')
    a = ap.parse_args()
    out = HERE / 'work' / ('lcd_' + Path(a.smf).stem)
    out.mkdir(parents=True, exist_ok=True)

    evs, tempos, div = S.events(a.smf)
    # 表示の通 (モデル 45 の 21 / 22) の時刻
    sec, last_tick, ti, tempo = 0.0, 0, 0, tempos[0][1]
    video = []
    for t, m, port in evs:
        while ti < len(tempos) and tempos[ti][0] <= t:
            sec += (tempos[ti][0] - last_tick) * tempo / div / 1e6
            last_tick, tempo = tempos[ti][0], tempos[ti][1]
            ti += 1
        sec += (t - last_tick) * tempo / div / 1e6
        last_tick = t
        if m[0] == 0xF0 and len(m) > 6 and m[3] == 0x45 and m[5] in (0x21, 0x22):
            video.append((sec, bytes(m)))
    sh = shadow_frames(video)
    sh_t = np.array([s for s, _ in sh])
    # 画面に出るのは 21 の時点の中身だけ (22 は裏で書き進める): 比べる相手は 21 ごとの絵
    shows = [i for i, (s, m) in enumerate(video) if m[5] == 0x21]

    # 液晶を取る時刻: 表示の通の時刻 (同じコマの通はまとめて最後の通) + snap
    snaps = []
    for i, (s, m) in enumerate(video):
        if m[5] == 0x21 and a.t0 <= s <= a.t1:
            snaps.append((s + a.snap, i))
    lines = S.script(a.smf, tail=0.5).lines
    timed, t = [], 0
    for line in lines:
        if line.startswith('wait '):
            t += int(line.split()[1])
        else:
            timed.append((t, 0, line))
    for k, (s, i) in enumerate(snaps):
        timed.append((int((s + LEAD) * SR), 1, f'lcd {out}/{k:05d}.pbm'))
    end = int((min(a.t1, sh_t[-1]) + 1 + LEAD) * SR)
    timed = sorted([e for e in timed if e[0] <= end])
    script, now = [], 0
    for t, _, line in timed:
        if t > now:
            script.append(f'wait {t - now}')
            now = t
        script.append(line)
    if not a.reuse:
        subprocess.run([X.DRIVER, X.ROMS, X.WAVE, str(out / 'trace')], input='\n'.join(script) + '\n', text=True,
                       capture_output=True)
        (out / 'trace').unlink(missing_ok=True)

    res, worst = [], []
    for k, (s, i) in enumerate(snaps):
        p = out / f'{k:05d}.pbm'
        if not p.exists():
            continue
        lcd = U.pbm(str(p))
        n = shows.index(i)
        cands = [(int((lcd != sh[shows[j]][1]).sum()), j - n) for j in range(max(0, n - a.win), min(len(shows), n + 4))]
        d, off = min(cands, key=lambda c: (c[0], abs(c[1])))
        res.append((s - a.snap, d, off))
        worst.append((d, k, lcd, sh[i][1]))
    r = np.array(res)
    np.save(out / 'diff.npy', r)
    print(f'液晶 {len(r)} 枚: 写しと完全一致 {np.mean(r[:, 1] == 0) * 100:.1f} %、差 平均 {r[:, 1].mean():.1f} / 最大 {r[:, 1].max():.0f} ドット')
    print('  一致した絵のずれ (21 の数):', {int(o): int((r[:, 2] == o).sum()) for o in np.unique(r[:, 2])} if a.win <= 20 else
          '中央 %.0f / 90 %% %.0f / 99 %% %.0f / 最大 %.0f コマ' % tuple(np.percentile(-r[:, 2], [50, 90, 99, 100])))
    bad = r[r[:, 1] > 0]
    if len(bad):
        print('  最初に違った時刻', round(bad[0, 0], 2), '秒、違うコマ', len(bad))
    worst.sort(key=lambda x: -x[0])
    imgs = []
    for d, k, lcd, s_ in worst[:6]:
        print(f'  {snaps[k][0] - a.snap:7.2f} 秒: {d} ドット')
        imgs += [lcd, s_]
    if imgs:
        U.png(imgs, str(out / 'worst.png'))


if __name__ == '__main__':
    main()
