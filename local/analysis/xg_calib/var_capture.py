#!/usr/bin/env python3
"""XG の Variation の種類ごとの録音 (第 112 回、Variation の校正の材料)。既定のパラメーター、SYSTEM つなぎ、Variation Return 64。

刺激: ch10 の Claves (0 秒、Variation の送り 127) と、ch1 の Drawbar Organ C4 (1.5〜2.5 秒、送り 127)。Reverb / Chorus の送りは 0。
録音を local/hwtest/xg_calib/var/<dev>_<MSB><LSB>.npy に置く (解析はあとで)。種類 00 00 (NO EFFECT) が原音だけの基準。

    local/venv/bin/python var_capture.py mu|sc [MSBLSB ...]
"""
import os
import sys
import numpy as np
import dual as D
sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools/custom')
sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools')
import toolpath  # noqa: E402,F401
import sc8850_xgbridge as XB  # noqa: E402

OUT = f'{D.OUT}/var'
TYPES = sorted({(m, l) for m, l, t, p in XB.XGFX})


def events(msb, lsb):
    # つなぎ方と種類を先に: MU1000 は Variation を SYSTEM に切り替えるとパートの送り (CC94) を 0 に戻す (2026-10-22)
    s = [D.xg((2, 1, 0x5a), 1), D.xg((2, 1, 0x40), msb, lsb), bytes.fromhex('b9 00 7f'), bytes.fromhex('b9 20 00'), bytes.fromhex('c9 00'), bytes.fromhex('b9 5b 00'), bytes.fromhex('b9 5d 00'),
         bytes.fromhex('b9 5e 7f'), bytes.fromhex('b9 07 7f'), D.xg((0x30, 0x4b, 0x05), 0), D.xg((0x30, 0x4b, 0x06), 0), D.xg((0x30, 0x4b, 0x07), 0x7f),
         bytes.fromhex('c0 10'), bytes.fromhex('b0 5b 00'), bytes.fromhex('b0 5d 00'), bytes.fromhex('b0 5e 7f'), bytes.fromhex('b0 07 64')]
    return [(-1.6 + 0.02 * k, m) for k, m in enumerate(s)] + [(0.0, bytes.fromhex('99 4b 7f')), (0.05, bytes.fromhex('89 4b 00')),
                                                               (1.5, bytes.fromhex('90 3c 64')), (2.5, bytes.fromhex('80 3c 00'))]


if __name__ == '__main__':
    dev = sys.argv[1]
    want = [(int(a[:2], 16), int(a[2:], 16)) for a in sys.argv[2:]] or TYPES
    os.makedirs(OUT, exist_ok=True)
    for msb, lsb in want:
        path = f'{OUT}/{dev}_{msb:02x}{lsb:02x}.npy'
        if os.path.exists(path):
            continue
        r = D.run(f'var_{dev}_{msb:02x}{lsb:02x}', events(msb, lsb), 5.0, setup_wait=2.5, devs=(dev,))
        np.save(path, r[dev].astype(np.float32))
        print(f'{msb:02x}{lsb:02x}', flush=True)
