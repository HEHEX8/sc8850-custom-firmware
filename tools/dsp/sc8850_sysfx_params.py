#!/usr/bin/env python3
"""GS のシステムのエフェクトのそれぞれのパラメーター (Reverb 40 01 30-37、Chorus 38-40、Delay 50-5A、EQ 40 02 00-03) が、
XP のチップのエフェクトの DSP のどこに落ちるか: 値 0 / 64 / 127 を置き、そのたびに両方のチップを吸い出し (xptrace の dumpxpdsp: PRAM、CRAM、
IRAM3)、変わるセルを報告する。勝手に動くセル (LFO で動く IRAM3 のセル) は、
同じ値で 2 回吸い出して見つけ、除く。

    local/venv/bin/python tools/dsp/sc8850_sysfx_params.py OUT.json
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_efx_tables import gs  # noqa: E402

ADDRS = list(range(0x400130, 0x400141)) + list(range(0x400150, 0x40015b)) + list(range(0x400200, 0x400204))
VALUES = (0, 64, 127)


def cells(path):
    b = open(path, 'rb').read()
    out = {}
    for i in range(288):
        out[('pram', i)] = struct.unpack('>I', b[4 * i:4 * i + 4])[0]
        out[('cram', i)] = struct.unpack('>H', b[1152 + 2 * i:1154 + 2 * i])[0]
    for i in range(64):
        out[('i3', i)] = struct.unpack('>I', b[1728 + 4 * i:1732 + 4 * i])[0]
    return out


def job(addr):
    d = tempfile.mkdtemp()
    lines = ['wait 3200', 'midi f0 41 10 42 12 40 01 38 03 04 f7' if False else 'wait 1', gs(0x400152, [0x40]), 'wait 9600']
    for v in VALUES:
        lines += [gs(addr, [v]), 'wait 16000']
        for c in (0, 1):
            lines += [f'dumpxpdsp {c} {d}/{v}_{c}a', 'wait 320', f'dumpxpdsp {c} {d}/{v}_{c}b']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, d + '/t'], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    res = {}
    for c in (0, 1):
        dumps = {v: cells(f'{d}/{v}_{c}a') for v in VALUES}
        jitter = {k for v in VALUES for k, x in cells(f'{d}/{v}_{c}b').items() if dumps[v][k] != x}
        changed = [k for k in dumps[0] if k not in jitter and len({dumps[v][k] for v in VALUES}) > 1]
        if changed:
            res[f'xp{c}'] = {f'{k[0]}[{k[1]}]': ['%x' % dumps[v][k] for v in VALUES] for k in changed}
    return addr, res


def main():
    out = {}
    with ThreadPoolExecutor(9) as ex:
        for addr, res in ex.map(job, ADDRS):
            out['%06X' % addr] = res
            print('%06X' % addr, {c: list(r.items())[:4] for c, r in res.items()}, flush=True)
    json.dump(out, open(sys.argv[1], 'w'), indent=1)


if __name__ == '__main__':
    main()
