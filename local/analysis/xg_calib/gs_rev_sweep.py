#!/usr/bin/env python3
"""SC-8850 の GS の Reverb: Character x Time → RT60 と大きさ (第 111 回、XG の種類を写すときの対応表)。8850 だけ、GS モード。
刺激は rev_types と同じ ch10 の Claves。鍵ごとの Reverb の送りは GS の NRPN 1D 4B = 127。

    local/venv/bin/python gs_rev_sweep.py            → results/gs_rev_sweep.json
"""
import json
import os
import dual as D
import measure as M

CHARS = {0: 'Room1', 1: 'Room2', 2: 'Room3', 3: 'Hall1', 4: 'Hall2', 5: 'Plate'}
TIMES = [16, 32, 48, 64, 80, 96, 104, 112, 127]
LEVELS = [32, 64, 96, 127]


def setup(send):
    return [bytes.fromhex('b9 5b') + bytes([send]), bytes.fromhex('b9 5d 00'), bytes.fromhex('b9 07 7f'),
            bytes.fromhex('b9 63 1d'), bytes.fromhex('b9 62 4b'), bytes.fromhex('b9 06 7f')]   # NRPN 1D 4B (Claves の Reverb) = 127


NOTE = [(0.0, bytes.fromhex('99 4b 7f')), (0.05, bytes.fromhex('89 4b 00'))]


def stim(extra, send=127):
    return [(-0.7 + 0.01 * k, m) for k, m in enumerate(setup(send))] + [(-0.5 + 0.02 * k, m) for k, m in enumerate(extra)] + NOTE


def gsrev(char, time, level=64):
    return [D.gs((0x40, 0x01, 0x31), char), D.gs((0x40, 0x01, 0x34), time), D.gs((0x40, 0x01, 0x33), level),
            D.gs((0x40, 0x01, 0x32), 0), D.gs((0x40, 0x01, 0x37), 0)]


if __name__ == '__main__':
    os.makedirs('results', exist_ok=True)
    dry = M.mono(D.run('gs_dry', stim([], 0), 7.0, devs=('sc',), reset=D.GS_RESET)['sc'])
    out = {}
    for c, cn in CHARS.items():
        for t in TIMES:
            x = M.mono(D.run(f'gs_{cn}_{t}', stim(gsrev(c, t)), 9.0, devs=('sc',), reset=D.GS_RESET)['sc'])
            st = M.wet_stats(x, dry, 8.5)
            out[f'{cn} {t}'] = {k: round(v, 3) for k, v in st.items()}
            print(f"{cn} {t:3d}: RT60 {st['rt']:.2f} (低 {st['rt_lo']:.2f} 中 {st['rt_mid']:.2f} 高 {st['rt_hi']:.2f})  大きさ {st['level']:+.1f} dB", flush=True)
    for lv in LEVELS:                                   # 大きさ: Hall1、Time 64
        x = M.mono(D.run(f'gs_level_{lv}', stim(gsrev(3, 64, lv)), 9.0, devs=('sc',), reset=D.GS_RESET)['sc'])
        st = M.wet_stats(x, dry, 8.5)
        out[f'level {lv}'] = {k: round(v, 3) for k, v in st.items()}
        print(f"Level {lv:3d}: 大きさ {st['level']:+.1f} dB  RT60 {st['rt']:.2f}", flush=True)
    json.dump(out, open('results/gs_rev_sweep.json', 'w'), indent=1)
