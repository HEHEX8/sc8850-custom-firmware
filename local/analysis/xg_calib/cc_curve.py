#!/usr/bin/env python3
"""XG の CC74 (Brightness) / CC71 (Harmonic Content) の効き方を 2 台で測る (第 112 回、おジャ魔女の 2 曲の「音量差」の調べ)。
1 音 (C4、1.5 秒) の 0.3〜1.3 秒の大きさ (dB) と、2 kHz より上の割合 (dB)。音色は Saw Lead (81) と Piano (0)。

    local/venv/bin/python cc_curve.py      → results/cc_curve.json
"""
import json
import numpy as np
import dual as D
import measure as M


def stat(a):
    m = M.mono(a)
    t0 = M.onset(m, 0.32)
    y = m[int((t0 + 0.3) * M.SR):int((t0 + 1.3) * M.SR)]
    return dict(level=float(10 * np.log10(np.mean(y ** 2) + 1e-20)), hi=float(10 * np.log10(np.mean(M.bandpass(y, 2000, 15000) ** 2) / np.mean(y ** 2))))


if __name__ == '__main__':
    out = {}
    for prog in (0x51, 0x00):
        for cc, vals in ((74, (0, 16, 32, 40, 48, 56, 64, 80, 96, 127)), (71, (0, 32, 64, 80, 96, 110, 127))):
            for v in vals:
                ev = [(-0.6, bytes([0xc0, prog])), (-0.58, bytes.fromhex('b0 5b 00')), (-0.56, bytes.fromhex('b0 5d 00')), (-0.54, bytes.fromhex('b0 5e 00')),
                      (-0.5, bytes([0xb0, cc, v])), (0.0, bytes.fromhex('90 3c 64')), (1.5, bytes.fromhex('80 3c 00'))]
                r = D.run(f'cc{prog}_{cc}_{v}', ev, 2.0, setup_wait=1.5)
                k = f'{prog} {cc} {v}'
                out[k] = {dev: stat(r[dev]) for dev in r}
                print(k, {d: (round(s['level'], 1), round(s['hi'], 1)) for d, s in out[k].items()}, flush=True)
                json.dump(out, open('results/cc_curve.json', 'w'), indent=1)
