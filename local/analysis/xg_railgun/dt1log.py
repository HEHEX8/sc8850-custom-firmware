#!/usr/bin/env python3
"""XG の SysEx / CC を流し、橋渡し (tools/custom/sc8850_xgbridge.py) が出した GS の DT1 を並べる (送り出しの場所 0x1010805- の書き込みから)。

    local/venv/bin/python local/analysis/xg_railgun/dt1log.py PROGRAM.bin "midi ..." ["midi ..." ...]
"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'tools'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_xgdata_check as C  # noqa: E402

BUF = 0x1010800


def dt1s(prog, msgs, data=None):
    roms = C.romdir(data, prog)
    lines = ['wait 3200', C.XG_ON, 'wait 16000', 'echo start']
    for m in msgs:
        lines += [m, 'wait 320']
    lines += ['wait 3200']
    env = dict(os.environ, XPTRACE_WRITEPC=f'{BUF + 5:x} {BUF + 10:x}')   # 範囲 [始め, 終わり)
    p = subprocess.run([X.DRIVER, roms, X.WAVE, tempfile.mktemp()], input='\n'.join(lines) + '\n', text=True,
                       capture_output=True, env=env)
    out, cur = [], {}
    for l in p.stderr.splitlines():
        f = l.split()
        if not f or f[0] != 'W':
            continue
        a, v = int(f[2], 16) - BUF, int(f[4], 16)
        if a == 5 and cur:
            out.append(cur)
            cur = {}
        cur[a] = v
    if cur:
        out.append(cur)
    return [' '.join(f'{d.get(k, 0):02x}' for k in range(5, 10)) for d in out]


if __name__ == '__main__':
    for x in dt1s(sys.argv[1], sys.argv[2:]):
        print(x)
