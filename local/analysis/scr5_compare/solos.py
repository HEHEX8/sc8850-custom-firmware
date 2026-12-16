#!/usr/bin/env python3
"""パートごとに、そのパートのノートが最も多い 8 秒をソロで両機に流して録る (dual.py を呼ぶ)。

    local/venv/bin/python local/analysis/scr5_compare/solos.py 曲.mid [パート ...]   (パートを省くと全パート)
"""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import dual  # noqa: E402

WIN = 8.0


def windows(path):
    """パート名 → (開始秒, ノート数)"""
    ons = {}
    for t, b, p in dual.events_with_port(path):
        if b[0] & 0xf0 == 0x90 and b[2]:
            ons.setdefault(f'{"AB"[p]}{(b[0] & 15) + 1}', []).append(t)
    out = {}
    for part, ts in ons.items():
        best = max((sum(1 for u in ts if s <= u < s + WIN), s) for s in ts)
        out[part] = (max(0.0, best[1] - 0.2), best[0])
    return out


if __name__ == '__main__':
    song = sys.argv[1]
    w = windows(song)
    parts = sys.argv[2:] or sorted(w, key=lambda s: ('AB'.index(s[0]), int(s[1:])))
    for part in parts:
        start, n = w[part]
        print(f'{part}: {start:.1f} 秒から {n} 音', flush=True)
        subprocess.run([sys.executable, f'{HERE}/dual.py', f'solo_{part}', song, f'{start:.2f}', str(WIN), part],
                       check=True, stdout=subprocess.DEVNULL)
