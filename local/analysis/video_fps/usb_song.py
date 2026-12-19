# 曲を USB のポート A で流して録る (近道 fastd が表示でない SysEx・ノートを元どおり通すかの確かめ、2026-12-19)
#   local/venv/bin/python local/analysis/video_fps/usb_song.py SONG.mid IMAGE.bin OUT.npy
import os, subprocess, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); R = HERE.split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common', f'{R}/tools/firmware', f'{R}/tools/custom']
import toolpath  # noqa
import numpy as np
import smf_to_xptrace as S, sc8850_bench as B, xp_probe as X
s = S.script(sys.argv[1], tail=2.0)
lines = []
for l in s.lines:
    if l.startswith('midi '):
        lines.append('midip 0 ' + l[5:])
    else:
        lines.append(l)
tmp = tempfile.mkdtemp(); raw = os.path.join(tmp, 'a.raw')
subprocess.run([X.DRIVER, B.emu_roms(sys.argv[2]), X.WAVE, os.path.join(tmp, 't'), raw], input='\n'.join(lines) + '\n', text=True, check=True, capture_output=True)
a = np.fromfile(raw, np.float32).reshape(-1, 2); np.save(sys.argv[3], a); print(sys.argv[3], len(a) / 32000, 's')
