#!/usr/bin/env python3
"""SC-8850 (純正) のエミュで、和音 (同じチャンネルに N 音同時) のノート・オンで SH-2 が XP にする仕事を数える。

    local/venv/bin/python local/analysis/xp6_noteon_cost/run8850.py N free|steal OUT
      free : ほかに鳴っている音なし
      steal: ほかの 14 パートが Strings を 5 音ずつ伸ばしてボイスを埋めた上で
1 回目: XP への全部の書き込み (XPTRACE_WRITEPC) を OUT.w に。--win: 塊の時刻から窓 (標本) だけ profile (97 ステートごとの標本) と readpc。
"""
import argparse, os, subprocess, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'tools'))
import toolpath  # noqa
import xp_probe as X

SR = 32000


def script(n, mode, win):
    s = ['wait 3200', 'midip 0 f0 41 10 42 12 40 00 7f 00 41 f7', 'wait 32000']
    chans = [c for c in range(16) if c != 9]
    for c in chans:                                    # SC-88Pro マップ (CC32 = 3)
        prog = 0 if c == 0 else 48
        s += [f'midip 0 {0xb0 | c:02x} 00 00', f'midip 0 {0xb0 | c:02x} 20 03', f'midip 0 {0xc0 | c:02x} {prog:02x}']
    s.append('wait 16000')
    if mode == 'steal':
        for i, c in enumerate(chans[1:]):
            for k in range(5):
                s.append(f'midip 0 {0x90 | c:02x} {40 + 3 * k + i % 7:02x} 50')
            s.append('wait 64')
        s.append('wait 32000')
    keys = [36 + k for k in range(n)]
    s += ['writes 1', 'mark burst']
    if win:
        s += ['profile 1 97', 'readpc a00000 a84000']
    s += [f'midip 0 90 {k:02x} 64' for k in keys]
    if win:
        s += [f'wait {win}', 'profile 0', 'readpc 0 0', 'mark end']
    s += ['wait 6400', 'writes 0']
    return s


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('n', type=int)
    ap.add_argument('mode', choices=['free', 'steal'])
    ap.add_argument('out')
    ap.add_argument('--win', type=int, default=0, help='codetrace / readpc の窓 (標本、32 kHz)')
    a = ap.parse_args()
    lines = script(a.n, a.mode, a.win)
    env = dict(os.environ, XPTRACE_WRITEPC='a00000 a84000', XPTRACE_WRITESP='1')
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, a.out], input='\n'.join(lines) + '\n', text=True,
                       capture_output=True, env=env)
    with open(a.out + '.w', 'w') as f:
        f.write(p.stderr)


if __name__ == '__main__':
    main()
