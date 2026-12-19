# 1 コマ (既定: 市松の全面) を送り、表示されるまでの CPU の居場所を標本で数える。VRD / VWR (輪の位置) も 5 ms ごとに読む
#   local/venv/bin/python local/analysis/video_fps/prof1.py IMAGE.bin [--ms 500] [--maxdata 280]
import argparse, collections, subprocess, sys, tempfile, os
HERE = os.path.dirname(os.path.abspath(__file__)); R = HERE.split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/firmware', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np
import sc8850_bench as B, xp_probe as X, sc8850_bitmapfx as FX
ap = argparse.ArgumentParser(); ap.add_argument('image'); ap.add_argument('--ms', type=int, default=500)
ap.add_argument('--maxdata', type=int, default=280); ap.add_argument('--npz', default=f'{HERE}/work/checker2.npz'); ap.add_argument('--enc', default='cur')
a = ap.parse_args()
b = bytes(np.load(a.npz)['bufs'][0])
sys.path.insert(0, HERE)
ms = (FX.frame_messages if a.enc == 'cur' else __import__(f'enc_{a.enc}').frame_messages)(None, b, maxdata=a.maxdata)
lcdd = tempfile.mkdtemp()
L = ['wait 64000', 'profile 1 97'] + [f'midip 0 {m.hex(" ")}' for m in ms]
for i in range(a.ms // 5):
    L += ['wait 160', f'echo T {(i + 1) * 5}', f'peek16 {FX.VRD + 2:x}', f'peek16 {FX.VWR + 2:x}', f'lcd {lcdd}/{i:05d}.pbm']
L += ['profile 0']
trf = tempfile.mktemp()
r = subprocess.run([X.DRIVER, B.emu_roms(a.image), X.WAVE, trf], input='\n'.join(L) + '\n', text=True, capture_output=True)
t = 0; last = None; hist = collections.Counter(); pcs = collections.Counter(); tot = 0
for line in open(trf, errors='replace').read().splitlines():
    p = line.split()
    if p[:1] == ['T']: t = int(p[1])
    elif p[:1] == ['K']:
        pass
    elif p[:1] == ['Q'] and len(p) >= 5:
        hist[int(p[1], 16) & ~0xff] += int(p[4]); tot += int(p[4]); pcs[int(p[1], 16)] += int(p[4])
    elif p[:1] == ['QS'] or p[:1] == ['QM']:
        print(line)
ks = [l.replace('E T', 'T').split() for l in r.stdout.splitlines() if l.startswith('K') or l.startswith('E T')]
cur = {}; tt = 0; prev = None
for p in ks:
    if p[0] == 'T': tt = int(p[1])
    else:
        cur[p[1]] = int(p[2], 16)
        if len(cur) == 2:
            v = tuple(cur.values())
            if v != prev: print(f'{tt:4d} ms 読む / 書く位置 {v}'); prev = v
            cur = {}
print('居場所 (256 B ごと、多い順)')
for k, n in hist.most_common(15):
    print(f'  {k:08x} {n:7d} {n / tot * 100:5.1f} %')
print('PC (多い順)')
for k, n in pcs.most_common(25):
    print(f'  {k:08x} {n:7d} {n / tot * 100:5.1f} %')
import sc8850_ui as U
want = np.array([FX.row_dots(b, y) for y in range(64)], bool); pv = None
for i in range(a.ms // 5):
    im = np.array(U.pbm(f'{lcdd}/{i:05d}.pbm')) != 0
    rows = sum(1 for y in range(64) if (im[y] != want[y]).any())
    if rows != pv: print(f'{(i + 1) * 5:4d} ms 液晶の違う行 {rows}'); pv = rows
