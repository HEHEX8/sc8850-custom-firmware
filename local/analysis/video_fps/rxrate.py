# 市松の全面 1 コマを送り、MSGBUF の書く位置 (FSTATE+8) と輪の書く位置を 0.25 ms ごとに読んで、受け取りの速さ (µs / バイト) を出す (2026-12-19)
import subprocess, sys, tempfile, os
HERE = os.path.dirname(os.path.abspath(__file__)); R = HERE.split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/firmware', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np
import sc8850_bench as B, xp_probe as X, sc8850_bitmapfx as FX
img = sys.argv[1]
b = bytes(np.load(f'{HERE}/work/checker2.npz')['bufs'][0])
ms = FX.frame_messages_mixed(None, b)
L = ['wait 64000'] + [f'midip 0 {m.hex(" ")}' for m in ms]
N = 400
for i in range(N):
    L += ['wait 8', f'peek16 {FX.VWR + 2:x}', f'peek16 {FX.FSTATE + 10:x}']
r = subprocess.run([X.DRIVER, B.emu_roms(img), X.WAVE, tempfile.mktemp()], input='\n'.join(L) + '\n', text=True, capture_output=True)
ks = [int(l.split()[2], 16) for l in r.stdout.splitlines() if l.startswith('K')]
vw, mp = ks[0::2], ks[1::2]
tot = sum(len(m) for m in ms)
# 受け取ったバイト数 = 輪に入った分 + 組み立て中の分
got = []
for i in range(N):
    w = vw[i]; p = mp[i] - (FX.MSGBUF & 0xffff) if mp[i] >= (FX.MSGBUF & 0xffff) else 0
    got.append(w + p)
t_end = next((i for i in range(N) if vw[i] >= tot), None)
print('通', [len(m) for m in ms], '合計', tot, 'B')
for i in range(0, N, 20):
    print(f'{(i + 1) * 0.25:6.2f} ms  輪 {vw[i]:5d}  組み立て {mp[i] - (FX.MSGBUF & 0xffff):5d}')
if t_end:
    print(f'全部入った: {(t_end + 1) * 0.25:.2f} ms → {(t_end + 1) * 250 / tot:.1f} µs / バイト')
