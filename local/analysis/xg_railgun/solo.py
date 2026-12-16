#!/usr/bin/env python3
"""指定したチャンネルのノートだけを残して鳴らす (ほかのチャンネルの設定のメッセージは残す)。

    local/venv/bin/python local/analysis/xg_railgun/solo.py SONG.mid NAME CH[,CH...]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import render as R  # noqa: E402

smf, name, chs = sys.argv[1], sys.argv[2], {int(c) - 1 for c in sys.argv[3].split(',')}
orig = R.S.events


def events(path):
    evs, tempos, div = orig(path)
    keep = [(t, m, p) for t, m, p in evs if not (m[0] & 0xe0 == 0x80 and (m[0] & 15) not in chs)]   # 8x / 9x を落とす
    return keep, tempos, div


R.S.events = events
data, prog = R.SETS[name]
R.X.ROMS = R.C.romdir(data, prog)
out = os.path.join(os.path.dirname(os.path.abspath(__file__)), f'{name}_ch{sys.argv[3].replace(",", "_")}.wav')
dur, peak = R.S.render(smf, out)
print(out, f'{dur:.1f} s')
