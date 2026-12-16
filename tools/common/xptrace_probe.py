#!/usr/bin/env python3
"""SMF をエミュ (local xptrace) で鳴らし、台本の決まった標本の位置に xptrace の命令を差し込む (第 117 回、2026-12-15)。
標本の位置は台本の始まり (writes 0 / wait 0.1 の前) からの 32 kHz の標本で、描いた音 (.raw) の標本の番号と同じ。
内部の時刻 (echo や書き込みの記録の now) から標本の位置を出すには、起動の 320000 (10 s) を引く。

    local/venv/bin/python tools/common/xptrace_probe.py SONG.mid OUT [--at LO:HI:STEP] [--cmd "xpio 0"] ... [--writes-from SEC] [--tail SEC]

- OUT.raw (float32 ステレオ)、OUT.out (標準出力)、OUT.err (標準エラーと終わりの値)、OUT.t / OUT.t1 (XP の書き込みの記録) を書く
- --at LO:HI:STEP: LO から HI の手前まで STEP ごとに、'echo @標本' と --cmd の命令を差し込む (--cmd は何度でも)
- --writes-from SEC: その秒から 'writes 1' (XP0 / XP1 のボイスのレジスターへの書き込みを OUT.t に記録)
- 環境変数 (XPTRACE_CPUSCALE、XPTRACE_WRITEPC="lo hi" で SH の書き込みを OUT.err に、など) はそのまま効く

例 (第 117 回の EFX の雑音の調べ):
    XPTRACE_CPUSCALE=64 ... xptrace_probe.py s.mid work/v64 --at 56800:56870:2 --cmd "xpvoices 0" --cmd "xpvoices 1"
    XPTRACE_CPUSCALE=64 ... xptrace_probe.py s.mid work/z --at 56700:56701:1 --cmd "lspclear eram"
    XPTRACE_CPUSCALE=64 XPTRACE_WRITEPC="5c0000 5c0010" ... xptrace_probe.py s.mid work/lw64   (LSP への書き込みの記録)
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from smf_to_xptrace import script  # noqa: E402


def build(smf, at=None, cmds=(), writes_from=None, tail=0.5):
    """台本の行を作る。wait を割って、指定の標本の位置に命令を入れる。"""
    s = script(smf, tail)
    marks = list(range(*at)) if at else []
    wmark = int(round(writes_from * X.SR)) if writes_from is not None else None
    out, t = [], 0

    def insert_until(end):
        nonlocal t, wmark
        while True:
            nxt = min([m for m in (marks[0] if marks else None, wmark) if m is not None], default=None)
            if nxt is None or nxt >= end:
                return
            if nxt > t:
                out.append(f'wait {nxt - t}')
                t = nxt
            if wmark is not None and nxt == wmark:
                out.append('writes 1')
                wmark = None
            if marks and marks[0] == nxt:
                marks.pop(0)
                out.append(f'echo @{nxt}')
                out.extend(cmds)

    for line in s.lines:
        if line.startswith('wait '):
            end = t + int(line.split()[1])
            insert_until(end)
            if end > t:
                out.append(f'wait {end - t}')
            t = end
        else:
            out.append(line)
    insert_until(1 << 62)
    return out


def run(lines, prefix):
    os.makedirs(os.path.dirname(os.path.abspath(prefix)), exist_ok=True)
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, prefix + '.t', prefix + '.raw'], input='\n'.join(lines) + '\n',
                       text=True, capture_output=True)
    open(prefix + '.out', 'w').write(r.stdout)
    open(prefix + '.err', 'w').write(r.stderr + f'\nrc={r.returncode}\n')
    return r.returncode


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('smf')
    ap.add_argument('out', help='出力の名前の頭 (OUT.raw / .out / .err / .t)')
    ap.add_argument('--at', help='LO:HI:STEP (標本)')
    ap.add_argument('--cmd', action='append', default=[])
    ap.add_argument('--writes-from', type=float)
    ap.add_argument('--tail', type=float, default=0.5)
    a = ap.parse_args()
    at = tuple(int(v) for v in a.at.split(':')) if a.at else None
    rc = run(build(a.smf, at, a.cmd, a.writes_from, a.tail), a.out)
    sys.exit(rc)
