# 映像だけの SMF を作る (実機で smfplay "Part A" で流す、2026-12-19)
#   local/venv/bin/python local/analysis/video_fps/make_smf.py FRAMES.npz OUT.mid [--fps 20] [--sec 10] [--enc mix|cur] [--full]
#   コマを繰り返して sec 秒にする。--full: 毎コマ全面を書き直す (前のコマを使わない)
import argparse, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__)); R = HERE.split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np
import sc8850_bitmapfx as FX
ap = argparse.ArgumentParser(); ap.add_argument('frames'); ap.add_argument('out')
ap.add_argument('--fps', type=float, default=20); ap.add_argument('--sec', type=float, default=10)
ap.add_argument('--enc', default='mix'); ap.add_argument('--full', action='store_true')
a = ap.parse_args()
bufs = [bytes(b) for b in np.load(a.frames)['bufs']]
enc = FX.frame_messages_mixed if a.enc == 'mix' else (lambda p, n: FX.frame_messages(p, n, maxdata=280))
TPB, TEMPO = 480, 500000                              # 1 tick = 1/960 秒
vlq = lambda v: bytes(([(v >> 21) & 0x7f | 0x80] if v >= 1 << 21 else []) + ([(v >> 14) & 0x7f | 0x80] if v >= 1 << 14 else [])
                      + ([(v >> 7) & 0x7f | 0x80] if v >= 1 << 7 else []) + [v & 0x7f])
trk, last, prev, nb = bytearray(b'\x00\xff\x51\x03' + TEMPO.to_bytes(3, 'big')), 0, None, 0
n = int(a.sec * a.fps)
for k in range(n):
    b = bufs[k % len(bufs)]
    ms = enc(None if (a.full or prev is None) else prev, b); prev = b
    t = round(k / a.fps * 960)
    for m in ms:
        trk += vlq(t - last) + b'\xf0' + vlq(len(m) - 1) + m[1:]; last = t; nb += len(m)
trk += b'\x00\xff\x2f\x00'
open(a.out, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, TPB) + b'MTrk' + struct.pack('>I', len(trk)) + trk)
print(f'{a.out}: {n} コマ、平均 {nb / n:.0f} B / コマ、{nb / a.sec / 1000:.1f} kB/s')
