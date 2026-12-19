# 市松の全面を n コマ続けて送り、受信の間の CPU の居場所を数える (2026-12-19)
#   local/venv/bin/python local/analysis/video_fps/prof_stream.py IMAGE.bin [--frames 3] [--ms 150]
import argparse, collections, subprocess, sys, tempfile, os
HERE = os.path.dirname(os.path.abspath(__file__)); R = HERE.split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/firmware', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np
import sc8850_bench as B, xp_probe as X, sc8850_bitmapfx as FX
ap = argparse.ArgumentParser(); ap.add_argument('image'); ap.add_argument('--frames', type=int, default=3); ap.add_argument('--ms', type=int, default=150)
ap.add_argument('--gran', type=lambda s: int(s, 0), default=0x100)
a = ap.parse_args()
bufs = np.load(f'{HERE}/work/checker2.npz')['bufs']
L = ['wait 64000', 'profile 1 97']
for k in range(a.frames):
    L += [f'midip 0 {m.hex(" ")}' for m in FX.frame_messages_mixed(None, bytes(bufs[k]))]
L += [f'wait {a.ms * 32}', 'profile 0']
trf = tempfile.mktemp()
subprocess.run([X.DRIVER, B.emu_roms(a.image), X.WAVE, trf], input='\n'.join(L) + '\n', text=True, capture_output=True)
h = collections.Counter(); pcs = collections.Counter(); tot = 0
for l in open(trf, errors='replace'):
    p = l.split()
    if p[:1] == ['Q'] and len(p) >= 5:
        n = int(p[4]); h[int(p[1], 16) & ~(a.gran - 1)] += n; pcs[int(p[1], 16)] += n; tot += n
    if p[:1] == ['QS']:
        print(l.strip())
for k, n in h.most_common(16):
    print(f'{k:08x} {n / tot * 100:5.1f} %')
print('PC')
for k, n in pcs.most_common(20):
    print(f'  {k:08x} {n / tot * 100:5.1f} %')
