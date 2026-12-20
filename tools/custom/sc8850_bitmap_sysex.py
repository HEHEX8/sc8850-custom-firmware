#!/usr/bin/env python3
"""160 x 64 の像を、SC-8850 の純正の全画面ビットマップの SysEx にする (ファームの変更は要らない)。実機で起動の
画面を試すため。

純正の係 (プログラム ROM 0x20d09c / 0x20cf4a): Roland のモデル ID 0x45 (表示)、番地 20 0n 00 への DT1、n = 0..15、
各 108 データ・バイト = 1728 バイト = 64 行 x 27 バイト、1 バイトに 6 画素 (ビット 5 = 左端、1 = 暗。162 列のうち
最後の 2 列は画面の外)。0x21f084 がページ n を表示のバッファーに写す。ページ 15 で「出す」旗が立ち、
像は数秒間画面全体を覆ってから演奏の画面に戻る (エミュ: 最後のページの 0.2-1.2 s 後に出て、
5 s で消える)。モデル 0x45 のほかの番地: 10 00 00 = 題の行の文字、10 01 00 = メーターの枠の 16 x 16 ドット
(SC-55 の流儀)。

    local/venv/bin/python tools/custom/sc8850_bitmap_sysex.py IMAGE.png OUT.mid [--invert] [--repeat SECONDS] [--dev 10]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_splash as SP  # noqa: E402
from sc8850_debug_entry import smf  # noqa: E402

ROWS, ROW_BYTES, PAGES, PAGE_BYTES = 64, 27, 16, 108


def pack(img):
    """img: (64, 160) の bool、True = 暗 -> 1728 バイト。"""
    out = []
    for y in range(ROWS):
        for b in range(ROW_BYTES):
            v = 0
            for i in range(6):
                x = b * 6 + i
                if x < img.shape[1] and img[y, x]:
                    v |= 0x20 >> i
            out.append(v)
    return out


def messages(img, dev=0x10):
    buf = pack(img)
    out = []
    for n in range(PAGES):
        body = [0x20, n, 0x00] + buf[n * PAGE_BYTES:(n + 1) * PAGE_BYTES]
        out.append(bytes([0xF0, 0x41, dev, 0x45, 0x12] + body + [(128 - sum(body) % 128) % 128, 0xF7]))
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('out')
    ap.add_argument('--invert', action='store_true')
    ap.add_argument('--repeat', type=float, default=0, help='30 s の間、N 秒ごとに送り直す (画面に出し続ける)')
    ap.add_argument('--dev', type=lambda s: int(s, 16), default=0x10)
    a = ap.parse_args()
    msgs = messages(SP.load(a.image, a.invert), a.dev)
    ev, t = [], 0.5
    for rep in range(int(30 / a.repeat) if a.repeat else 1):
        for m in msgs:
            ev.append((t, m)); t += 0.04
        t += a.repeat - 0.04 * len(msgs) if a.repeat else 0
    ev.append((t + 6.0, bytes([0xB0, 0x07, 100])))          # 最後のイベントが終わりの印
    open(a.out, 'wb').write(smf(ev, 'SC-8850 bitmap: ' + os.path.basename(a.image)))
    print(a.out, len(msgs), '通、1 通', len(msgs[0]), 'バイト')
