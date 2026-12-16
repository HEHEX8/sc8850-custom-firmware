#!/usr/bin/env python3
"""Free voices of the SC-8850 through a song, in the emulator: plays SONG.mid (SMF port meta -> USB ports A-D) and reads
the firmware's free-voice count (RAM 0x10004ac, out of 128; ASGN steals a voice for every note-on once it is 0, which
is what makes dense songs drag: docs/解析記録.md rounds 56-58) every --every seconds. Prints the minimum per span of
--span seconds and the share of samples with fewer than --low free voices.

    local/venv/bin/python tools/hwtest/sc8850_voicecheck.py SONG.mid [--every 0.05] [--span 8] [--low 10]

A song stays clear of voice stealing when the minimum keeps above 0; aim for a margin (e.g. 10).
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
        print(f'{i * a.every:6.1f}-{(i + len(chunk)) * a.every:6.1f} s  free voices min {min(chunk):3d}  mean {sum(chunk) / len(chunk):5.1f}')
    print(f'overall min {min(v)}, samples below {a.low}: {sum(1 for x in v if x < a.low)} of {len(v)}, at 0: {sum(1 for x in v if x == 0)}')


if __name__ == '__main__':
    main()
