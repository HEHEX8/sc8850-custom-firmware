#!/usr/bin/env python3
"""上限が効いているとき、演奏画面の規格の表示が反転するかを、エミュの液晶の画像で確かめる (第 117 回、Build 0153)。
場面ごとに液晶を PBM で書き出し、左上 (x 0〜17、y 11〜17) の黒の割合と、その付近を文字で出す。PNG も work/ に。
    SC8850_ROMS=<0153 以降の像> local/venv/bin/python local/analysis/mapcap_ext/test_lcd.py"""
import os, subprocess, sys, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import test_cmd as T, test_modes as M
X = T.X
def pbm(path):
    """エミュの lcd が書く P1 (ASCII) の PBM を読む。1 = 黒"""
    t = open(path).read().split()
    w, h = int(t[1]), int(t[2])
    return np.array([[c == '1' for c in row] for row in t[3:3 + h]], np.uint8).reshape(h, w)
SCENES = [
    ('GS、上限なし', [f'midi {M.MODES["GS リセット"]}']),
    ('GS、上限 55', [f'midi {M.MODES["GS リセット"]}', 'wait 16000', f'midi {T.mapset(1)}']),
    ('GS、上限 55 → 8850', [f'midi {M.MODES["GS リセット"]}', 'wait 16000', f'midi {T.mapset(1)}', 'wait 16000', f'midi {T.mapset(4)}']),
    ('GM1、上限 88Pro', [f'midi {T.mapset(3)}', 'wait 16000', f'midi {M.MODES["GM1 System On"]}']),
    ('GM2、上限 55', [f'midi {T.mapset(1)}', 'wait 16000', f'midi {M.MODES["GM2 System On"]}']),
    ('XG、上限 55', [f'midi {T.mapset(1)}', 'wait 16000', f'midi {M.MODES["XG System On"]}']),
]
if __name__ == '__main__':
    try:
        from PIL import Image
    except ImportError:
        Image = None
    os.makedirs(os.path.join(HERE, 'work'), exist_ok=True)
    for k, (name, lines) in enumerate(SCENES):
        tmp = tempfile.mkdtemp(); p = os.path.join(tmp, 'l.pbm')
        subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), os.path.join(tmp, 'a.raw')],
                       input='\n'.join(['writes 0', 'wait 200000'] + lines + ['wait 32000', f'lcd {p}']) + '\n', text=True, capture_output=True)
        if not os.path.exists(p):
            print(f'== {name}: 液晶の画像が出ない'); continue
        im = pbm(p)
        print(f'== {name}: 左上の黒の割合 {im[11:18, 0:18].mean():.2f}')
        for row in im[9:19, 0:22]: print('   ' + ''.join('#' if v else '.' for v in row))
        if Image: Image.fromarray(((1 - im) * 255).astype(np.uint8)).resize((im.shape[1] * 3, im.shape[0] * 3), Image.NEAREST).save(os.path.join(HERE, 'work', f'lcd_{k}.png'))
