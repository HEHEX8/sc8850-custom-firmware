#!/usr/bin/env python3
"""歪み系の Variation (DISTORTION / OVERDRIVE / AMP SIMULATOR) で P1 (Drive) を動かし、持続音の倍音の増え方を測る (第 112 回)。
SYSTEM つなぎ、送り 127、Return 64 (var_capture と同じ刺激)。基準は var_capture の 00 00 の録音。

    local/venv/bin/python var_drive.py mu|sc      → results/var_drive_<dev>.json
"""
import json
import os
import sys
import numpy as np
import dual as D
import var_capture as V
import var_compare as C

TYPES = {'DISTORTION': 0x49, 'OVERDRIVE': 0x4a, 'AMP SIM': 0x4b}
DRIVES = [0, 16, 32, 48, 64, 96, 127]
FINE = [1, 2, 3, 4, 6, 8, 11]          # 8850 は Drive 16 でもう MU1000 の 127 より強いので、その下を細かく

if __name__ == '__main__':
    dev = sys.argv[1]
    ref = np.load(f'{V.OUT}/{dev}_0000.npy').astype(float)
    path = f'results/var_drive_{dev}.json'
    out = json.load(open(path)) if os.path.exists(path) else {}
    for n, msb in TYPES.items():
        for v in (DRIVES + FINE if dev == 'sc' else DRIVES):
            k = f'{n} {v}'
            if k in out:
                continue
            ev = V.events(msb, 0)
            # 8850 は EFX の型の切り替えの最中に送ると値が乱れた (2026-10-22) ので、Drive は切り替えの約 1 秒あと (刺激の 0.4 秒前) に
            ev.append((-0.4, D.xg((2, 1, 0x42), 0, v)) if dev == 'sc' else (ev[1][0] + 0.01, D.xg((2, 1, 0x42), 0, v)))
            r = D.run(f'vdrv_{dev}_{msb:02x}_{v}', sorted(ev, key=lambda e: e[0]), 5.0, setup_wait=2.5, devs=(dev,))[dev]
            s = C.stats(r, ref)
            out[k] = s
            print(k, round(s['hi_db'], 1), round(s['tone_db'], 1), flush=True)
            json.dump(out, open(path, 'w'), indent=1)
