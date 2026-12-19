# Bad Apple の左右の帯 (中身は 37〜122 列) の塗り方ごとの全編のデータ量 (2026-12-19)
#   blank: 点けない / extend: 端の色を伸ばす (元の 160x64 の作り) / free: 行ごとに 点けない・伸ばす・前のコマのまま の安い方 (送り手が選ぶ)
import sys, os
sys.path[:0] = [os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../tools/custom')]
import numpy as np, sc8850_bitmapfx as FX
L, R = 37, 123
src = np.load(sys.argv[1])['bufs']
imgs = [np.array([FX.row_dots(bytes(b), y) for y in range(64)], bool) for b in src]
pol = sys.argv[2]
def cands(row):
    c = row.copy(); b = row.copy(); b[:L] = False; b[R:] = False
    e = row.copy(); e[:L] = row[L]; e[R:] = row[R - 1]
    return b, e
tot = 0; prev = None; inv = 0
for k, im in enumerate(imgs):
    if pol == 'blank':
        new = im.copy(); new[:, :L] = False; new[:, R:] = False
    elif pol == 'extend':
        new = im.copy(); new[:, :L] = im[:, L:L + 1]; new[:, R:] = im[:, R - 1:R]
    else:
        new = im.copy()
        for y in range(64):
            b, e = cands(im[y]); opts = [b, e]
            if prev is not None:
                p = im[y].copy(); p[:L] = prev[y, :L]; p[R:] = prev[y, R:]; opts.append(p)
            def cost(r):
                if prev is not None and (r == prev[y]).all():
                    return 0
                return len(FX.transitions(list(r.astype(int))))
            new[y] = min(opts, key=cost)
    nb = FX.pack(new.tolist())
    if prev is not None:
        st = {}
        tot += sum(map(len, FX.frame_messages_mixed(FX.pack(prev.tolist()), nb, stats=st))); inv += st.get('inv', 0)
    prev = new
print(f'{pol:7s} 全編 {tot} B (1 コマ平均 {tot / (len(imgs) - 1):.0f} B)、反転を使ったコマ {inv}')
