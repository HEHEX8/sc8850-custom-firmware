# 素材ごとに、今の符号 (21 / 22、Elias γ) で 1 コマが何バイトになるか (SysEx のバイト、F0〜F7 込み) と、受信の上限 (1 パケット 3 バイト 86 µs) で何 fps 出るか
#   <PIL のある python> local/analysis/video_fps/size.py DIR [DIR...]
import os, sys, glob
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../tools/custom'))
import sc8850_bitmapfx as FX
US_PKT = 86.0
for d in sys.argv[1:]:
    fs = sorted(glob.glob(os.path.join(d, '*.png')))
    bufs = [FX.pack((~(np.asarray(Image.open(f).convert('L')) >= 128)).tolist()) for f in fs]
    sizes = []
    prev = bufs[0]
    for b in bufs[1:]:
        sizes.append(sum(len(m) for m in FX.frame_messages(prev, b, maxdata=4000)))
        prev = b
    s = np.array(sizes)
    tr = np.mean([len(FX.transitions(FX.row_dots(bufs[len(bufs)//2], y))) for y in range(64)])
    print(f'{os.path.basename(d):10s} 1 コマ 平均 {s.mean():6.0f} B  最大 {s.max():6d} B  1 行の境目 {tr:5.1f}  '
          f'受信の上限で 平均 {1000 / (s.mean() / 3 * US_PKT / 1000):5.1f} fps  最大のコマ {1000 / (s.max() / 3 * US_PKT / 1000):5.1f} fps')
