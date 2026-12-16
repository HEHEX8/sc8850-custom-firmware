#!/usr/bin/env python3
"""XG のエフェクトの番地 (02 01 00-75、02 40 00-1F) に 0 / 64 / 127 を送り、CPU の例外が出ないか、そのあと音が鳴るかをエミュで確かめる
(第 111 回: P1 の改造が pool 語を壊して固まったのを、実機より先に見つけるため)。

    local/venv/bin/python local/analysis/xg_calib/emu_fx_fuzz.py PROGRAM.bin [DATA.bin]
"""
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools')
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_xgdata_check as C  # noqa: E402

prog = sys.argv[1]
data = sys.argv[2] if len(sys.argv) > 2 else None
roms = C.romdir(data, prog)
bad = []
for mid, los in ((0x01, range(0x00, 0x76)), (0x40, range(0x00, 0x20))):
    for lo in los:
        lines = ['wait 3200', C.XG_ON, 'wait 16000']
        for v in (0, 0x40, 0x7f):
            lines += [f'midi f0 43 10 4c 02 {mid:02x} {lo:02x} {v:02x} f7', 'wait 640']
        lines += ['midi 90 3c 64', 'wait 3200', 'midi 80 3c 00', 'wait 1600']
        tr = tempfile.mktemp()
        wav = tempfile.mktemp()
        p = subprocess.run([X.DRIVER, roms, X.WAVE, tr, wav], input='\n'.join(lines) + '\n', text=True, capture_output=True,
                           env=dict(os.environ, XPTRACE_EXC='1'))
        exc = [l for l in p.stderr.splitlines() if l.startswith('X ')]
        import numpy as np
        a = np.fromfile(wav, np.float32) if os.path.exists(wav) else np.zeros(1)
        peak = float(np.abs(a[-int(32000 * 0.15) * 2:]).max()) if a.size > 20000 else 0.0
        for f in (tr, wav):
            if os.path.exists(f):
                os.remove(f)
        if exc or peak < 1e-4:
            bad.append((f'02 {mid:02x} {lo:02x}', len(exc), exc[:1], peak))
print('問題', len(bad), bad[:20])
