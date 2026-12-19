# 市松 (と裏返し) の映像 SMF を、送り方を変えて作る (2026-12-19、どの印が引き金かの切り分け)
#   local/venv/bin/python make_variant.py OUT.mid --fps 60 --sec 10 [--noinv] [--nonow] [--full] [--enc mix|cur]
import argparse, os, struct, sys
R = os.path.abspath(__file__).split('/local/')[0]; sys.path[:0] = [f'{R}/tools', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np, sc8850_bitmapfx as FX
ap = argparse.ArgumentParser(); ap.add_argument('out'); ap.add_argument('--fps', type=float, default=60); ap.add_argument('--sec', type=float, default=10)
ap.add_argument('--noinv', action='store_true'); ap.add_argument('--nonow', action='store_true'); ap.add_argument('--full', action='store_true')
ap.add_argument('--enc', default='mix'); ap.add_argument('--frames', default=f'{R}/local/analysis/video_fps/work/checker2.npz')
a = ap.parse_args()
bufs = [bytes(b) for b in np.load(a.frames)['bufs']]
def enc(p, n):
    if a.enc == 'cur': return FX.frame_messages(p, n, maxdata=280)
    return FX.frame_messages_mixed(p, n, allow_inv=not a.noinv, now=not a.nonow)
vlq = lambda v: bytes(([(v >> 21) & 0x7f | 0x80] if v >= 1 << 21 else []) + ([(v >> 14) & 0x7f | 0x80] if v >= 1 << 14 else [])
                      + ([(v >> 7) & 0x7f | 0x80] if v >= 1 << 7 else []) + [v & 0x7f])
trk, last, prev, nb = bytearray(b'\x00\xff\x51\x03' + (500000).to_bytes(3, 'big')), 0, None, 0
n = int(a.sec * a.fps)
for k in range(n):
    b = bufs[k % len(bufs)]; ms = enc(None if (a.full or prev is None) else prev, b); prev = b
    t = round(k / a.fps * 960)
    for m in ms: trk += vlq(t - last) + b'\xf0' + vlq(len(m) - 1) + m[1:]; last = t; nb += len(m)
trk += b'\x00\xff\x2f\x00'
open(a.out, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480) + b'MTrk' + struct.pack('>I', len(trk)) + trk)
print(f'{a.out}: {n} コマ、平均 {nb / n:.0f} B / コマ')
