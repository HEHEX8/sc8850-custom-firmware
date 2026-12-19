# エミュで SMF をいくつか続けて鳴らし (間に秒の空き)、全体を npy に録る (2026-12-19)
#   SC8850_ROMS=... local/venv/bin/python emu_seq.py OUT.npy A.mid [B.mid ...]   (ポートの指定の無い SMF は Part A へ)
import os, sys, subprocess, tempfile
R = os.path.abspath(__file__).split('/local/')[0]
sys.path[:0] = [f'{R}/tools', f'{R}/tools/common']
import toolpath  # noqa
import numpy as np
import smf_to_xptrace as S
X = S.X
lines = []
for k, f in enumerate(sys.argv[2:]):
    s = S.script(f, tail=2.0)
    for l in s.lines:
        if k > 0 and (l.startswith('boot') or l.startswith('wait-boot')): continue
        lines.append('midip 0 ' + l[5:] if l.startswith('midi ') else l)
    if k == 0:
        first = list(lines)
ram = os.environ.get('DUMPRAM')
if ram: lines.append(f'dumpram {ram}')
print(len(lines), '行')
tmp = tempfile.mkdtemp(); raw = os.path.join(tmp, 'a.raw')
r = subprocess.run([X.DRIVER, X.ROMS if 'SC8850_ROMS' not in os.environ else os.environ['SC8850_ROMS'], X.WAVE, os.path.join(tmp, 't'), raw],
                   input='\n'.join(lines) + '\n', text=True, capture_output=True)
a = np.fromfile(raw, np.float32).reshape(-1, 2); np.save(sys.argv[1], a); print(sys.argv[1], len(a) / 32000, 's')
