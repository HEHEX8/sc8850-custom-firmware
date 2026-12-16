#!/usr/bin/env python3
"""実機の録音 (work/*.npy) を、完全な無音のあとの頭でそろえて、SC-55 (CC#32 = 1) と 8850 (CC#32 = 4) の音と比べる (第 117 回)。
録り方: mk_note.py で n1.mid / n4.mid、tools/hwtest/sc8850_mapset.py 55 のあと sc8850_hwrec.py n4.mid work/cap55_1.npy 4 など。
    local/venv/bin/python local/analysis/mapcap_ext/cmp_hw.py work/lsb1_1.npy work/lsb4.npy"""
import glob, os, sys
import numpy as np
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'work')
def seg(f):
    x = np.load(f).astype(float); m = np.abs(x).max(1); nz = np.nonzero(m > 0)[0]
    starts = ([nz[0]] if nz[0] > 2000 else []) + list(nz[np.nonzero(np.diff(nz) > 2000)[0] + 1])
    if not starts: return None
    i = starts[-1]
    return x[i:i + 24000] if i + 24000 <= len(x) else None
r = lambda x, y: 20 * np.log10(np.sqrt(((x - y) ** 2).mean()) / np.sqrt((y ** 2).mean()) + 1e-12)
ref55, ref88 = seg(sys.argv[1]), seg(sys.argv[2])
for f in sorted(glob.glob(os.path.join(D, '*.npy'))):
    s = seg(f)
    if s is not None:
        print(f'{os.path.basename(f):16s} SC-55 との差 {r(s, ref55):6.1f} dB   8850 との差 {r(s, ref88):6.1f} dB')
