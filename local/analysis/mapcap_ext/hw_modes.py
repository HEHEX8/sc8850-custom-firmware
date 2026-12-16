#!/usr/bin/env python3
"""実機で、機種の上限が GS・GM1 で効き、GM2・XG で効かないかを音で確かめる (第 117 回、Build 0153)。
モードごとに、上限 55 と上限なし (8850) で同じ曲 (モードの SysEx → CC#0 = 0 / CC#32 = 0 / PC 0 → 鍵 60 を 1 s) を録り、差 (dB) を出す。
基準として、GS で CC#32 = 1 (SC-55 マップ) を上限なしで録り、上限 55 の GS と比べる。録音は work/hwm_*.npy。
    local/venv/bin/python local/analysis/mapcap_ext/hw_modes.py [--cmp-only]"""
import os, struct, subprocess, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
PY = os.path.join(ROOT, 'local', 'venv', 'bin', 'python')
W = os.path.join(HERE, 'work')
MODES = {'gs': 'f0 41 10 42 12 40 00 7f 00 41 f7', 'gm1': 'f0 7e 7f 09 01 f7',
         'gm2': 'f0 7e 7f 09 03 f7', 'xg': 'f0 43 10 4c 00 00 7e 00 f7'}
def vlq(v):
    b = [v & 0x7f]; v >>= 7
    while v: b.insert(0, (v & 0x7f) | 0x80); v >>= 7
    return bytes(b)
def song(path, mode, lsb):
    sx = bytes.fromhex(MODES[mode])
    ev = [(0, b'\xf0' + vlq(len(sx) - 1) + sx[1:]), (960, bytes([0xb0, 0, 0])), (0, bytes([0xb0, 32, lsb])), (48, bytes([0xc0, 0])),
          (480, bytes([0x90, 60, 100])), (960, bytes([0x80, 60, 0])), (480, bytes([0xb0, 123, 0]))]
    trk = b''.join(vlq(d) + m for d, m in ev) + b'\x00\xff\x2f\x00'
    open(path, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480) + b'MTrk' + struct.pack('>I', len(trk)) + trk)
def seg(f):
    """2000 標本以上の完全な無音のあとの、最後の音の頭から 24000 標本"""
    x = np.load(f).astype(float); m = np.abs(x).max(1); nz = np.nonzero(m > 0)[0]
    if not len(nz): return None
    starts = ([nz[0]] if nz[0] > 2000 else []) + list(nz[np.nonzero(np.diff(nz) > 2000)[0] + 1])
    if not starts: return None
    i = starts[-1]
    return x[i:i + 24000] if i + 24000 <= len(x) else None
def d(x, y):
    return 20 * np.log10(np.sqrt(((x - y) ** 2).mean()) / np.sqrt((y ** 2).mean()) + 1e-12)
def rec(name, mode, lsb, cap):
    mid = os.path.join(W, f'{name}.mid'); out = os.path.join(W, f'{name}.npy')
    song(mid, mode, lsb)
    for k in range(3):   # smfplay の始まりがばらつくので、音が入らなければ録り直す
        subprocess.run([PY, os.path.join(ROOT, 'tools/hwtest/sc8850_mapset.py'), cap], check=True, capture_output=True)
        subprocess.run([PY, os.path.join(ROOT, 'tools/hwtest/sc8850_hwrec.py'), mid, out, '8'], check=True, capture_output=True)
        if seg(out) is not None: return
    print(f'{name}: 音が録れない')
if __name__ == '__main__':
    os.makedirs(W, exist_ok=True)
    jobs = [('hwm_ref55', 'gs', 1, '8850')] + [(f'hwm_{m}_{c}', m, 0, c) for m in MODES for c in ('55', '8850')]
    if '--cmp-only' not in sys.argv:
        for j in jobs: rec(*j)
        subprocess.run([PY, os.path.join(ROOT, 'tools/hwtest/sc8850_mapset.py'), '8850'], capture_output=True)
    S = {j[0]: seg(os.path.join(W, j[0] + '.npy')) for j in jobs}
    print(f'基準 (GS、CC#32 = 1) と GS 上限 55 の差 {d(S["hwm_gs_55"], S["hwm_ref55"]):6.1f} dB')
    for m in MODES:
        a, b = S[f'hwm_{m}_55'], S[f'hwm_{m}_8850']
        print(f'{m:4s} 上限 55 と上限なしの差 {d(a, b):6.1f} dB   上限 55 と SC-55 マップの基準の差 {d(a, S["hwm_ref55"]):6.1f} dB')
