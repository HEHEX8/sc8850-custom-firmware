#!/usr/bin/env python3
"""8850 だけ、GS モード: EFX の Reverb (01 55) の Type (Room1〜Hall2) x Time → RT60 / 大きさ (第 112 回、Reverb 系の Variation の換算の材料)。
EFX はパート 10 (40 40 22 = 1)、刺激は Claves (var_p1 の Reverb 系と同じ)、Balance は 127 (効果音だけ)。基準は EFX を Thru (00 00) にした録音。

    local/venv/bin/python gs_efxrev_sweep.py [Type Time ...]      → results/gs_efxrev_sweep.json
"""
import json
import os
import sys
import numpy as np
import dual as D
import measure as M


def dt1(addr, *data):
    body = list(addr) + list(data)
    return bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + body + [(128 - sum(body) % 128) % 128, 0xF7])


def events(efx, typ=None, time=None):
    # 実機は EFX の型を替えた直後のパラメーターを捨てる (2026-10-22: Balance / Type / Time が効かなかった)。型は先に、パラメーターは 1 秒あとに
    pre = [(-2.6, dt1((0x40, 0x03, 0x00), *efx)), (-2.55, dt1((0x40, 0x40, 0x22), 1))]
    s = []
    if typ is not None:
        s.append(dt1((0x40, 0x03, 0x03), typ))
    if time is not None:
        s.append(dt1((0x40, 0x03, 0x05), time))
    if typ is not None:
        s.append(dt1((0x40, 0x03, 0x07), 127))     # Balance = 効果音だけ (既定は原音寄りで、効果音が −16 dB と小さく RT60 が測れなかった)
    s += [bytes.fromhex('b9 5b 00'), bytes.fromhex('b9 5d 00'), bytes.fromhex('b9 5e 00'), bytes.fromhex('b9 07 7f')]
    for msb in (0x1d, 0x1e, 0x1f):
        s += [bytes([0xb9, 0x63, msb]), bytes([0xb9, 0x62, 0x4b]), bytes([0xb9, 0x06, 0])]
    return pre + [(-1.6 + 0.02 * k, m) for k, m in enumerate(s)] + [(0.0, bytes.fromhex('99 4b 7f')), (0.05, bytes.fromhex('89 4b 00'))]


def run(name, ev):
    return M.mono(D.run(name, ev, 4.5, setup_wait=3.5, devs=('sc',), reset=D.GS_RESET)['sc'])


if __name__ == '__main__':
    path = 'results/gs_efxrev_sweep.json'
    out = json.load(open(path)) if os.path.exists(path) else {}
    dry = run('gsefx_dry', events((0, 0)))
    args = [int(a) for a in sys.argv[1:]]
    plan = list(zip(args[::2], args[1::2])) or [(t, v) for t in range(6) for v in (0, 16, 32, 48, 64, 80, 96, 112, 127)]
    for t, v in plan:
        k = f'{t} {v}'
        if k in out:
            continue
        s = M.wet_stats(run(f'gsefx_{t}_{v}', events((1, 0x55), t, v)), dry, secs=4.0)
        out[k] = {kk: vv for kk, vv in s.items() if not kk.endswith(('_lo', '_mid', '_hi'))}
        print(k, {kk: round(vv, 2) for kk, vv in out[k].items()}, flush=True)
        json.dump(out, open(path, 'w'), indent=1)
