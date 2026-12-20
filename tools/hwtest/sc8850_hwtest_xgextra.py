#!/usr/bin/env python3
"""XG の追加 (tools/custom/sc8850_xgextra.py、Build 0028) の実機での聞かせ。GS に対応のない XG のパラメーターを
区間ごとに 1 つずつ鳴らし、追加の入った版が Build 0027 以前と違って聞こえるようにする。

  0-7 秒   パート 1 の Velocity Limit 64-96 (08 00 6D / 6E): ピアノの音をベロシティー 50、80、110、50、80、110、80、80 で。
           追加あり: ベロシティー 80 の音だけ鳴る (8 のうち 5)。なし: 8 つとも鳴る。
  8-14 秒  パート 2 の Pitch EG (08 01 69 = Initial Level +63、6A = Attack Time 64): 矩形波のリードの音。追加あり: どの音も
           1 オクターブ上から始まり、約 0.45 秒かけて滑り下りる。なし: 音高は動かない。
  15-23 秒 ドラムセットアップ 1 (パート 10): キック 36 の Filter Cutoff を -56、続いて +63 (30 24 0B)、スネア 38 の Pitch Fine +63 セント (30 26 01) と
           EG Attack +48 (30 26 0D)。追加あり: キックがこもってから明るく、スネアは鋭く柔らかい立ち上がり。なし: 変わらない。
  24 秒    GS リセット。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_xgextra.py OUTDIR
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_hwtest_xgbugs import XG_ON, notes, xg  # noqa: E402

SEGMENTS = [(0.0, 7.0), (8.0, 14.0), (15.0, 23.0)]


def events():
    ev = [(0.0, XG_ON)]
    # 1: パート 1 (ピアノ) の Velocity Limit 64-96
    ev += [(0.5, bytes([0xc0, 0])), (0.6, xg([0x08, 0x00, 0x6d], [0x40])), (0.65, xg([0x08, 0x00, 0x6e], [0x60]))]
    for i, v in enumerate((50, 80, 110, 50, 80, 110, 80, 80)):
        ev += notes(0, [60 + (i % 4) * 2], 1.0 + i * 0.7, 0, 0.5, v)
    # 2: パート 2 (矩形波のリード) の Pitch EG: Initial Level +63 (深さ 12 半音で 1 オクターブ)、Attack Time 64 (約 0.45 秒)
    ev += [(7.8, bytes([0xc1, 80])), (7.9, xg([0x08, 0x01, 0x69], [0x7f])), (7.95, xg([0x08, 0x01, 0x6a], [0x40]))]
    ev += notes(1, [60, 62, 64, 65, 67], 8.2, 1.1, 0.9, 100)
    ev += [(13.6, xg([0x08, 0x01, 0x69], [0x40]))]
    # 3: ドラムセットアップ 1 (パート 10): キックのカットオフ -56 から +63、スネアの Pitch Fine +63 セントと EG Attack +48
    ev += [(14.8, xg([0x30, 0x24, 0x0b], [0x08]))]
    ev += notes(9, [36] * 4, 15.2, 0.5, 0.2, 110)
    ev += [(17.1, xg([0x30, 0x24, 0x0b], [0x7f]))]
    ev += notes(9, [36] * 4, 17.3, 0.5, 0.2, 110)
    ev += notes(9, [38] * 3, 19.4, 0.5, 0.2, 110)
    ev += [(20.8, xg([0x30, 0x26, 0x01], [0x7f])), (20.85, xg([0x30, 0x26, 0x0d], [0x70]))]
    ev += notes(9, [38] * 3, 21.0, 0.7, 0.5, 110)
    ev.append((24.0, GS_RESET))
    return ev


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    data = smf(events(), 'SC8850 XG EXTRA')
    open(os.path.join(out, 'SC8850_XG_EXTRA.mid'), 'wb').write(data)
    print('SC8850_XG_EXTRA.mid', len(data), 'bytes')


if __name__ == '__main__':
    main()
