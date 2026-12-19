#!/usr/bin/env python3
"""今の液晶ビットマップの差分 (21/22 の行の変わり目の符号) で、Bad Apple の各フレームが何バイトになるかを測る。

    local/venv/bin/python local/analysis/bitmap_compress/measure.py [画像フォルダ]
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / 'tools' / 'custom'))
import sc8850_bitmapfx as FX  # noqa: E402

WORK = Path(__file__).resolve().parent / 'work'
WORK.mkdir(exist_ok=True)
SRC = Path(sys.argv[1] if len(sys.argv) > 1 else '~/Claude/BADAPPLE_8850/work/lcd160x64')


def load_all():
    fs = sorted(SRC.glob('*.png'))
    # 画像は True = 白。液晶は 1 = 黒
    return [~(np.asarray(Image.open(f).convert('L')) >= 128) for f in fs]


if __name__ == '__main__':
    imgs = load_all()
    np.save(WORK / 'badapple_lcd.npy', np.array(imgs))
    prev, sizes = None, []
    for im in imgs:
        buf = FX.pack(im.tolist())
        ms = FX.frame_messages(prev, buf)
        sizes.append(sum(len(m) for m in ms))
        prev = buf
    s = np.array(sizes[1:])
    print('フレーム数', len(imgs), '合計', s.sum(), 'B  平均', s.mean().round(1), 'B/フレーム')
    print('最大', s.max(), ' 99%', np.percentile(s, 99), ' 90%', np.percentile(s, 90), ' 中央', np.median(s))
    sec = np.convolve(s, np.ones(30), 'valid')
    print('1 秒窓の最大', sec.max(), 'B/s  (DIN 3125 B/s)  3125 を超える秒窓', (sec > 3125).mean().round(3))
    print('2000 B/s を超える秒窓', (sec > 2000).mean().round(3), ' 1000 超', (sec > 1000).mean().round(3))
    np.save(WORK / 'badapple_cur_sizes.npy', s)
