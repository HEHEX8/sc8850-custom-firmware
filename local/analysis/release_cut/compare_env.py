# 2 つの録音 (単体 / SOLO の代わり) の包絡を、実機・エミュで並べて絵にする (2026-12-19)
import sys, os, wave, numpy as np
from PIL import Image, ImageDraw
D = os.path.dirname(os.path.abspath(__file__))
def raw(p):
    if p.endswith('.npy'): a = np.load(p); sr = 32000
    else:
        b = open(p, 'rb').read(); i = 12; ch = 2; sr = 32000; fmt = 3; bits = 32
        while i < len(b):
            cid, n = b[i:i+4], int.from_bytes(b[i+4:i+8], 'little')
            if cid == b'fmt ':
                fmt, ch, sr = int.from_bytes(b[i+8:i+10], 'little'), int.from_bytes(b[i+10:i+12], 'little'), int.from_bytes(b[i+12:i+16], 'little')
                bits = int.from_bytes(b[i+22:i+24], 'little')
            if cid == b'data':
                raw = b[i+8:i+8+n]; break
            i += 8 + n + (n & 1)
        a = (np.frombuffer(raw, np.float32) if fmt == 3 else np.frombuffer(raw, {16: np.int16, 32: np.int32}[bits]) / 2.0 ** (bits - 1))
        a = a.reshape(-1, ch).astype(np.float64)
    return a, sr
def load(p):
    a, sr = raw(p)
    m = np.abs(a).max(axis=1)
    hop = sr // 200                                  # 5 ms
    env = np.array([m[i:i + hop].max() for i in range(0, len(m) - hop, hop)])
    return env
def align(env, ref):
    # 最初に音が出る所でそろえる
    on = lambda e: int(np.argmax(e > e.max() * 0.05))
    return env[max(0, on(env) - on(ref)):]
if __name__ != '__main__':
    pass
else:
  pairs = [('実機', f'{D}/rec/clip_A03_0-25_hw.wav', f'{D}/rec/clip_soloA03_0-25_hw.wav'),
           ('エミュ純正', f'{D}/work/clip_A03_0-25_stock.npy', f'{D}/work/clip_soloA03_0-25_stock.npy'),
           ('エミュ0178', f'{D}/work/clip_A03_0-25_0178.npy', f'{D}/work/clip_soloA03_0-25_0178.npy')]
  t0, t1 = float(sys.argv[1]), float(sys.argv[2]); W, H = 1400, 200
  img = Image.new('RGB', (W, H * 3 + 20), 'white'); dr = ImageDraw.Draw(img)
  for r, (name, a, b) in enumerate(pairs):
      ea = load(a); eb = load(b); eb = align(eb, ea)
      i0, i1 = int(t0 * 200), int(t1 * 200)
      for env, col in ((ea, (0, 120, 255)), (eb, (255, 60, 0))):
          seg = 20 * np.log10(env[i0:i1] + 1e-6); y = H - 10 - (np.clip(seg, -80, 0) + 80) / 80 * (H - 20)
          pts = [(k * W / (i1 - i0), r * H + yy) for k, yy in enumerate(y)]
          dr.line(pts, fill=col, width=1)
      dr.text((5, r * H + 3), f'{name}  青=単体  赤=ほかを音量 0 (SOLO の代わり)  {t0}〜{t1} 秒  縦 0〜-80 dB', fill='black')
      da = 20 * np.log10(ea[i0:i1] + 1e-6); db = 20 * np.log10(eb[i0:i1] + 1e-6); n = min(len(da), len(db))
      print(f'{name}: 単体より 10 dB 以上小さい 5 ms の数 {int(np.sum(db[:n] < da[:n] - 10))} / {n}')
  img.save(f'{D}/work/env_{t0}_{t1}.png')
