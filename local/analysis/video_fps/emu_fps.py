# エミュで、映像だけ (演奏なし) を USB で決まったフレームレートで送り、液晶を 5 ms ごとに取って、丸ごと表示されたコマを数える (2026-12-19)
#   local/venv/bin/python local/analysis/video_fps/emu_fps.py FRAMES.npz IMAGE.bin [--fps 30] [--sec 6] [--enc NAME]
#   FRAMES.npz: pack 済みのコマ (prep.py が作る、1728 B x n)
# 出すもの: 送ったコマ数、液晶に丸ごと出たコマ数 (= 出せた fps)、送ってから出るまでの遅れ (中央 / 最大)、2 コマの混ざりの割合
import argparse, os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
R = HERE.split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/firmware', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np
import sc8850_bench as B, xp_probe as X, sc8850_ui as U, sc8850_bitmapfx as FX
SR = 32000
ap = argparse.ArgumentParser()
ap.add_argument('frames'); ap.add_argument('image')
ap.add_argument('--fps', type=float, default=30); ap.add_argument('--sec', type=float, default=6)
ap.add_argument('--enc', default='cur', help='符号: cur (今の 21)、または enc_<名前>.py の frame_messages')
ap.add_argument('--snap-ms', type=float, default=5); ap.add_argument('--maxdata', type=int, default=280); ap.add_argument('--full', action='store_true', help='毎コマ全面を丸ごと書き直す (前のコマを使わない)')
a = ap.parse_args()
bufs = list(np.load(a.frames)['bufs'])
n = min(len(bufs), int(a.sec * a.fps) + 1)
if a.enc == 'cur':
    enc = FX.frame_messages
else:
    sys.path.insert(0, HERE); enc = __import__(f'enc_{a.enc}').frame_messages
d = tempfile.mkdtemp()
lines, now, sent = ['wait 64000'], 0, []         # 起動を 2 秒待つ
prev = None
t0 = 64000
events = []
for k in range(n):
    msgs = enc(None if a.full else prev, bytes(bufs[k]), maxdata=a.maxdata)
    prev = bytes(bufs[k])
    t = t0 + int(k * SR / a.fps)
    events.append((t, k, msgs))
nbytes = sum(sum(len(m) for m in ms) for _, _, ms in events[1:])
snaps = []
end = t0 + int(n * SR / a.fps) + SR
step = int(SR * a.snap_ms / 1000)
tl = [(t, 0, k, ms) for t, k, ms in events] + [(t, 1, i, None) for i, t in enumerate(range(t0, end, step))]
tl.sort(key=lambda e: (e[0], e[1]))
cur = 64000
for t, kind, k, ms in tl:
    if t > cur:
        lines.append(f'wait {t - cur}'); cur = t
    if kind == 0:
        lines += [f'midip 0 {m.hex(" ")}' for m in ms]
    else:
        lines.append(f'lcd {d}/{k:05d}.pbm'); snaps.append((t, k))
print("液晶の置き場", d); open(f"{d}/script.txt", "w").write("\n".join(lines))
subprocess.run([X.DRIVER, B.emu_roms(a.image), X.WAVE, f'{d}/t'], input='\n'.join(lines) + '\n', text=True, capture_output=True)
# 液晶が完全なコマの絵に切り替わった回数を数える (同じ絵の繰り返しでも数えられるように)。遅れ = その絵を最後に送った時刻から
imgs = [np.array([FX.row_dots(bytes(bufs[k]), y) for y in range(64)], bool).tobytes() for k in range(n)]
valid = set(imgs)
shown, lat, mixed, last = 0, [], 0, None
for t, i in snaps:
    p = f'{d}/{i:05d}.pbm'
    if not os.path.exists(p):
        continue
    img = (np.array(U.pbm(p)) != 0).tobytes()
    if img not in valid:
        mixed += 1
        continue
    if img != last:
        sent = [ev for ev in events if ev[0] <= t and imgs[ev[1]] == img]
        if sent and sent[-1][1] > 0:
            shown += 1
            lat.append((t - sent[-1][0]) / SR * 1000)
        last = img
dur = n / a.fps
print(f'{os.path.basename(a.frames):14s} 符号 {a.enc:6s} 送った {n} コマ ({nbytes / max(1, n - 1):.0f} B / コマ)  液晶の切り替わり {shown} 回 = {shown / dur:5.1f} fps  '
      f'遅れ 中央 {np.median(lat) if lat else 0:6.1f} ms 最大 {max(lat) if lat else 0:6.1f} ms  混ざり {mixed / max(1, len(snaps)) * 100:4.1f} %')
