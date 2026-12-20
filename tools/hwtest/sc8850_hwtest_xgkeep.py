#!/usr/bin/env python3
"""XG を保つ改造 (tools/custom/sc8850_xgkeep.py) とモードの表示 (tools/custom/sc8850_modedisp.py) の実機の試験。
隠れた XG モードへ 1 回だけ切り替え、そのあと何の設定も送らずに 90 秒鳴らす SMF。鳴っている間にパネルを触れる。

0 秒で XG System On。1 秒から、パート 1 は 2 秒ごとに Electric Piano の和音、パート 2 はバンク MSB 127 (XG のドラムキット) で
0.5 秒ごとにキック・スネア・ハットを鳴らす。パート 2 でモードを耳で聞き分ける: XG ならドラムキット。純正のファームが
パネルのキーでリセットした後 (GS に戻る) は、パート 2 は同じキーを弾くただの Piano 1 になる。パート 10 は使わない。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_xgkeep.py local/hwtest/SC8850_XG_KEEP.mid
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import smf  # noqa: E402

XG_ON = bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7')
LENGTH = 90.0


def events():
    ev = [(0.0, XG_ON),
          (0.8, bytes([0xc0, 4])),                                   # part 1: E.Piano 1
          (0.8, bytes([0xb1, 0, 127])), (0.8, bytes([0xb1, 32, 0])), (0.8, bytes([0xc1, 0]))]   # パート 2: XG のドラムキット
    chords = [(60, 64, 67), (57, 60, 64), (53, 57, 60), (55, 59, 62)]
    t, i = 1.0, 0
    while t < LENGTH:
        for k in chords[i % 4]:
            ev += [(t, bytes([0x90, k, 80])), (t + 1.9, bytes([0x80, k, 0]))]
        for j in range(4):
            key = (36, 42, 38, 42)[j]
            ev += [(t + j * 0.5, bytes([0x91, key, 100])), (t + j * 0.5 + 0.2, bytes([0x81, key, 0]))]
        t += 2.0
        i += 1
    return ev


if __name__ == '__main__':
    open(sys.argv[1], 'wb').write(smf(events(), 'SC-8850 XG keep test'))
    print(sys.argv[1])
