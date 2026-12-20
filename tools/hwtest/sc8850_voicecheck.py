#!/usr/bin/env python3
"""曲を通した SC-8850 の空きボイスをエミュで見る。SONG.mid を鳴らし (SMF のポートのメタ -> USB のポート A-D)、
ファームの空きボイス数 (RAM 0x10004ac、128 のうち。0 になると ASGN がノートオンのたびにボイスを奪い、
これが密な曲のもたつきの元: docs/解析記録.md 第 56-58 回) を --every 秒ごとに読む。--span 秒の区間ごとの最小と、
空きが --low より少ない標本の割合を出す。

    local/venv/bin/python tools/hwtest/sc8850_voicecheck.py SONG.mid [--every 0.05] [--span 8] [--low 10]

最小が 0 より上に保たれれば、その曲はボイスの奪い合い (voice stealing) を起こさない。余裕 (例 10) を目安にする。
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402

SR = 32000
FREE = 0x10004ac


def free_voices(smf, every):
    song = S.script(smf, tail=1.0).lines[1:]
    out, t, nxt, step = [], 0, int(every * SR), int(every * SR)
    for line in song:
        if line.startswith('wait '):
            n = int(line.split()[1])
            while t + n >= nxt:
                out += [f'wait {nxt - t}', f'peek16 {FREE:x}']
                n -= nxt - t
                t = nxt
                nxt += step
            out.append(f'wait {n}')
            t += n
        else:
            out.append(line)
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'], input='\n'.join(['writes 0'] + out) + '\n', text=True,
                       capture_output=True)
    return [int(line.split()[2], 16) for line in p.stdout.splitlines() if line.startswith('K ')]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('smf')
    ap.add_argument('--every', type=float, default=0.05)
    ap.add_argument('--span', type=float, default=8.0)
    ap.add_argument('--low', type=int, default=10)
    a = ap.parse_args()
    v = free_voices(a.smf, a.every)
    per = int(a.span / a.every)
    for i in range(0, len(v), per):
        chunk = v[i:i + per]
        print(f'{i * a.every:6.1f}-{(i + len(chunk)) * a.every:6.1f} s  空きボイス 最小 {min(chunk):3d}  平均 {sum(chunk) / len(chunk):5.1f}')
    print(f'全体の最小 {min(v)}、{a.low} 未満の標本: {len(v)} のうち {sum(1 for x in v if x < a.low)}、0 の標本: {sum(1 for x in v if x == 0)}')


if __name__ == '__main__':
    main()
