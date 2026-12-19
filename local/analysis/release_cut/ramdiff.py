# 市松 → 裏返しを、反転の通 (inv) と生の行 (noinv) で送り、RAM を比べる (2026-12-19)
import os, sys, subprocess, tempfile, struct
R = os.path.abspath(__file__).split('/local/')[0]; sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np, xp_probe as X, sc8850_bitmapfx as FX
roms = os.environ['SC8850_ROMS']
c = [bytes(b) for b in np.load(f'{R}/local/analysis/video_fps/work/checker2.npz')['bufs']]
def run(inv, n_frames):
    L = ['writes 0', 'wait 64000']
    prev = None
    for k in range(n_frames):
        ms = FX.frame_messages_mixed(prev, c[k % 2], allow_inv=inv, now=False) if prev else FX.frame_messages_mixed(None, c[0], now=False)
        prev = c[k % 2]
        for m in ms: L.append('midip 0 ' + m.hex(' '))
        L.append('wait 3200')
    L.append('wait 32000')
    tmp = tempfile.mkdtemp(); ram = os.path.join(tmp, 'r.bin'); L += [f'dumpram {ram}']
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(tmp, 't'), os.path.join(tmp, 'a.raw')], input='\n'.join(L) + '\n', text=True, capture_output=True)
    return np.frombuffer(open(ram, 'rb').read(), np.uint8)
n = int(sys.argv[1]) if len(sys.argv) > 1 else 3
a = run(True, n); b = run(False, n); a0 = run(False, n)
noise = np.where(b != a0)[0]                         # 同じ入力で違う所 (時刻などのゆれ)
d = np.where(a != b)[0]; d = np.setdiff1d(d, noise)
# 映像の置き場
skip = [(0x1078c00, 0x1078f00), (0x107a000, 0x107a6c0), (0x107c000, 0x107e000)]
base = 0x1000000
cand = [x + base for x in d if not any(s <= x + base < e for s, e in skip)]
print('RAM の大きさ', hex(len(a)), '違い', len(d), '映像の置き場の外', len(cand), 'ゆれ', len(noise))
# まとまりで出す
runs = []
for x in cand:
    if runs and x - runs[-1][1] <= 16: runs[-1][1] = x
    else: runs.append([x, x])
for s, e in runs[:60]:
    print(f'  {s:#x}-{e:#x} ({e - s + 1} B)  inv: {a[s-base:e-base+1][:16].tobytes().hex(" ")}  noinv: {b[s-base:e-base+1][:16].tobytes().hex(" ")}')
