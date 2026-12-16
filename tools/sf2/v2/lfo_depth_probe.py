#!/usr/bin/env python3
"""LFO の深さの単位を測る: エミュで ROM の 1 パーシャルを書き換え、深さのバイト 1 つだけを動かして揺れの振幅を見る。

    local/venv/bin/python tools/sf2/v2/lfo_depth_probe.py

試験の音色は SC-55 マップの Piano 1 (レコード 1409、パーシャル 1 だけ鳴る)。TVF・ピッチのエンベロープの深さを 0、
LFO2 の深さを 0、LFO1 は速さ 50 (5 Hz)・ディレイなしにして、LFO1 の深さ (音高 +15、TVF +34-35、TVA +56-57) と
LFO2 の深さ (+16-17、+36-37、+58-59、速さ +08-09 = 0x0ccc ≒ 5 Hz) を 1 つずつ入れる。
出力: 深さ → 振幅 (音高: 0x1200 の単位、TVF: カットオフの値 c に戻した 1/256 単位、TVA: 0x1400 の比)。
"""
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_rom import TONES  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_env as F  # noqa: E402

REC = 1409
HDR = TONES + REC * 256 + 0x0c
P1 = TONES + REC * 256 + 0x24


def script(patches):
    s = X.Script()
    # 見出し: LFO1 速さ 50、ディレイ 0、フェード最速 (0xffff)、波形 0 (三角)
    s.rompatch(HDR + 0x02, bytes([0]))
    s.rompatch(HDR + 0x05, bytes([50]))
    s.rompatch(HDR + 0x07, bytes([0, 0xff, 0xff]))
    base = {0x15: b'\x00', 0x16: b'\x00\x00', 0x34: b'\x00\x00', 0x36: b'\x00\x00', 0x56: b'\x00\x00', 0x58: b'\x00\x00',
            0x18: b'\x00\x00', 0x38: b'\x00\x00', 0x06: b'\x00', 0x08: b'\x0c\xcc', 0x0a: b'\xff\xff', 0x0c: b'\xff\xff',
            0x2f: bytes([64])}
    base.update(patches)
    for off, data in base.items():
        s.rompatch(P1 + off, data)
    s.writes(0)
    for m in X.normalize_state():
        s.midi(m)
    s.wait(0.3)
    s.program(0, 0, 1, 0)
    s.wait(0.3)
    s.writes(1)
    s.note(0, 60, 127, 2.0, 0.2, 'n')
    return s


def amplitude(seg, bank):
    w = [x for x in seg['writes'] if x[2] == bank and x[0] >= seg['on'] + 32000 and x[0] < seg['on'] + 62000]
    if not w:
        return 0.0
    voice = max(set((x[1], x[3]) for x in w), key=lambda v: sum(1 for x in w if (x[1], x[3]) == v))
    v = np.array([x[4] & ~1 for x in w if (x[1], x[3]) == voice], float)
    if bank == 0x1300:
        # 目的値 = 4 x 表 0x5aac(c)。表をほぼ直線とみて c に戻す (341.33 表単位 = 256)
        v = v / 4 / 341.333 * 256
    if bank == 0x1400:
        v = v / 0x20000
    return float((v.max() - v.min()) / 2)


def main():
    cases = []
    for k in (10, 50, 100):
        cases.append(('LFO1 音高 +15', 0x1200, {0x15: bytes([k])}, k))
    for k in (32, 256, 1024):
        cases.append(('LFO1 TVF +34', 0x1300, {0x34: k.to_bytes(2, 'big')}, k))
        cases.append(('LFO1 TVA +56', 0x1400, {0x56: k.to_bytes(2, 'big')}, k))
        cases.append(('LFO2 音高 +16', 0x1200, {0x16: k.to_bytes(2, 'big')}, k))
        cases.append(('LFO2 TVF +36', 0x1300, {0x36: k.to_bytes(2, 'big')}, k))
        cases.append(('LFO2 TVA +58', 0x1400, {0x58: k.to_bytes(2, 'big')}, k))
    res = X.run_many([script(p) for _, _, p, _ in cases], jobs=8)
    for (name, bank, _, k), (segs, _) in zip(cases, res):
        a = amplitude(segs['n'], bank)
        extra = ''
        if bank == 0x1200:
            extra = f'= {a / 16384 * 1200:.2f} cent'
            if '+15' in name:
                extra += f' (表 0x4724[{k}] = {F.u16s(0x4724 + 2 * k, 1)[0] / 10:.1f} cent)'
        print(f'{name:14s} 深さ {k:5d} → 振幅 {a:10.3f} {extra}  1 あたり {a / k:.5f}')


if __name__ == '__main__':
    main()
