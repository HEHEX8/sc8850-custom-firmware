#!/usr/bin/env python3
"""実機の不具合の確かめ (第 112 回): EFX の型を替えた直後のパラメーターが捨てられるか。GS モード (改造の橋渡しを通らない)。
EFX を Distortion (01 11) にし、Drive (40 03 03) を「型の 20 ms あと」と「1 秒あと」に 0 / 127 で送り、ch1 の Organ の高い倍音の割合を比べる。
直後でも 1 秒あとでも同じなら捨てていない。

    local/venv/bin/python efx_switch_drop.py      (sc だけ)
"""
import numpy as np
import dual as D
import measure as M
import gs_efxrev_sweep as G

SR = M.SR


def events(delay, drive):
    s = [(-2.6, G.dt1((0x40, 0x03, 0x00), 0x01, 0x11)), (-2.6 + delay, G.dt1((0x40, 0x03, 0x03), drive)), (-2.4 + delay, G.dt1((0x40, 0x41, 0x22), 1)),
         (-1.0, bytes.fromhex('c0 10')), (-0.98, bytes.fromhex('b0 5b 00')), (-0.96, bytes.fromhex('b0 5d 00'))]
    return s + [(0.0, bytes.fromhex('90 3c 64')), (1.0, bytes.fromhex('80 3c 00'))]


def hi(a):
    m = M.mono(a)
    t0 = M.onset(m, 0.32)
    y = m[int((t0 + 0.2) * SR):int((t0 + 0.9) * SR)]
    return 10 * np.log10(np.mean(M.bandpass(y, 2000, 15000) ** 2) / np.mean(y ** 2))


if __name__ == '__main__':
    for delay in (0.02, 1.0):
        for drive in (0, 127):
            r = D.run(f'efxdrop_{int(delay * 1000)}_{drive}', events(delay, drive), 1.5, setup_wait=3.5, devs=('sc',), reset=D.GS_RESET)['sc']
            print(f'型の {delay:.2f} 秒あと Drive {drive:3d}: 高い倍音 {hi(r):+.1f} dB', flush=True)
