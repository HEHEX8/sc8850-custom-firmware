#!/usr/bin/env python3
"""XG -> GS の橋渡し (tools/custom/sc8850_xgbridge.py、Build 0026) の実機の試し: 純正のファームが無視する XG のエフェクトの
パラメーターを、区間ごとに 1 つの機能ずつ使う SMF。橋渡しのある版とない版で音が違って聞こえる。

  0-6 s    Variation = XG の既定 (Delay L,C,R、システム): ch 1 で E.Piano のスタッカート、Variation Send 127、Return 96。
           橋渡しあり: システムの Delay のエコー。なし: ドライ。
  7-13 s   Variation Type FLANGER (システム。LFO Freq 48、Depth 127、Feedback 112)、ch 2 で Strings の和音、Variation Send 127。
           橋渡しあり: ch 2 に Stereo Flanger (EFX)。
  14-20 s  Insertion Effect 1 = DISTORTION、Drive 96、パート 3: ch 3 でクリーン・ギターのパワー・コード。橋渡しあり: 歪む。
  21-26 s  Multi EQ の Gain 1 +12 dB / Gain 5 -12 dB (-> システムの EQ の Low / High Gain)、ch 4 でブラスの和音。橋渡しあり: こもって低音が強い。
  27-31 s  Drum Setup 1 のスネア (鍵 38) の Variation Send 127 とパート 10 の Variation Send 127: ch 10 でスネアを打つ。橋渡しあり: エコー (システムの Delay)。
  33 s     GS リセット。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_xgbridge.py OUTDIR
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_hwtest_xgbugs import XG_ON, notes, xg  # noqa: E402

SEGMENTS = [(0.0, 6.0), (7.0, 13.0), (14.0, 20.0), (21.0, 26.0), (27.0, 31.0)]


def events():
    ev = [(0.0, XG_ON)]
    # 1: 既定の variation (Delay L,C,R、システム)、Variation Send つきの E.Piano のスタッカート
    ev += [(0.5, bytes([0xc0, 4])), (0.6, xg([0x08, 0x00, 0x14], [0x7f])), (0.7, xg([0x02, 0x01, 0x56], [0x60]))]
    ev += notes(0, [60, 67, 72, 64, 60, 67, 72, 64], 1.0, 0.6, 0.12)
    # 2: Variation = ストリングスに Flanger (システムの接続: Variation Send > 0 のパート)
    ev += [(6.8, xg([0x02, 0x01, 0x40], [0x43, 0x00])), (6.85, xg([0x02, 0x01, 0x42], [0x00, 0x30, 0x00, 0x7f, 0x00, 0x70])),   # LFO Freq, Depth, Feedback
           (6.9, bytes([0xc1, 48])), (6.95, xg([0x08, 0x01, 0x14], [0x7f]))]
    ev += notes(1, [[55, 62, 67, 71]], 7.2, 0, 5.3, 90)
    # 3: Insertion 1 = クリーン・ギターに Distortion、パート 3
    ev += [(13.8, xg([0x03, 0x00, 0x00], [0x49, 0x00])), (13.85, xg([0x03, 0x00, 0x02], [0x60])), (13.9, xg([0x03, 0x00, 0x0c], [0x02])), (13.95, bytes([0xc2, 27]))]
    ev += notes(2, [[40, 47, 52], [43, 50, 55], [45, 52, 57], [40, 47, 52]], 14.2, 1.4, 1.2, 110)
    # 4: ブラスに Multi EQ の低域 +12 dB / 高域 -12 dB
    ev += [(20.8, bytes([0xc3, 61])), (20.9, xg([0x02, 0x40, 0x01], [0x4c])), (20.95, xg([0x02, 0x40, 0x11], [0x34]))]
    ev += notes(3, [[62, 66, 69, 74]], 21.2, 0, 4.5, 90)
    # 5: ドラムの設定 1 のスネアの Variation Send (-> Delay Send)
    ev += [(26.8, xg([0x30, 0x26, 0x07], [0x7f])), (26.85, xg([0x08, 0x09, 0x14], [0x7f])), (26.9, xg([0x02, 0x01, 0x56], [0x7f]))]   # 鍵の送りはパートの送りで倍率がかかる。return 127
    ev += notes(9, [38] * 6, 27.2, 0.6, 0.1, 110)
    ev += [(32.0, xg([0x02, 0x40, 0x01], [0x40])), (32.05, xg([0x02, 0x40, 0x11], [0x40]))]
    ev.append((33.0, GS_RESET))
    return ev


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)
    data = smf(events(), 'SC8850 XG BRIDGE')
    open(os.path.join(out, 'SC8850_XG_BRIDGE.mid'), 'wb').write(data)
    print('SC8850_XG_BRIDGE.mid', len(data), 'バイト')


if __name__ == '__main__':
    main()
