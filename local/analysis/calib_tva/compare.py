#!/usr/bin/env python3
"""実機とエミュの録音を音ごとに比べる: 鳴り始め (最初に 0 でない標本) をそろえ、
保持の音量 (0.3〜0.9 s の RMS) で利得を合わせ、頭 (0〜80 標本の 20 標本ずつの RMS の比) と、離鍵から音量が -20/-40/-60/-80/-100 dB に下がる時刻を出す。
    local/venv/bin/python local/analysis/calib_tva/compare.py stim.mid.json work/A.npy work/B.npy ...
録り方: tools/hwtest/sc8850_hwrec.py stim.mid work/hw1.npy 29 / tools/common/smf_to_xptrace.py stim.mid work/emu.npy"""
import json, sys
import numpy as np
SR = 32000
stim = json.load(open(sys.argv[1] if __name__ == '__main__' else __file__.rsplit('/', 1)[0] + '/stim.mid.json'))['notes']
def onsets(x):
    """音ごとの鳴り始め。最初の音は「1 ms の最大が 1e-4 を超える最初」の手前の最初の 0 でない標本、
    ほかは刺激の時刻の差で目安を出し、その前後 0.15 s で急な立ち上がりを探す (前の音の尾が残っていてもよいように)。"""
    m = np.abs(x).max(1)
    mm = np.maximum.reduce([np.roll(m, -i) for i in range(32)])
    i0 = int(np.argmax(mm > 1e-4))
    j = i0
    while j > 0 and m[j - 1] > 0: j -= 1
    first = j
    res = []
    for k, n in enumerate(stim):
        exp = first + int((n['on'] - stim[0]['on']) * SR)
        lo, hi = max(0, exp - int(0.15 * SR)), min(len(m), exp + int(0.15 * SR))
        seg = m[lo:hi]
        e = np.convolve(seg, np.ones(16) / 16, 'same')
        thr = max(1e-6, 30 * np.median(e[:int(0.05 * SR)]) + 1e-7)
        i = int(np.argmax(e > thr))
        j = i
        while j > 0 and 0 < seg[j - 1] < thr: j -= 1
        res.append(lo + j)
    return res
def env(x, a, b): return np.sqrt((x[a:b] ** 2).mean()) + 1e-20
def db(v): return 20 * np.log10(v)
if __name__ == '__main__':
    data = {f: np.load(f).astype(np.float64) for f in sys.argv[2:]}
    ons = {f: onsets(x) for f, x in data.items()}
    for k, n in enumerate(stim):
        print(f"== {n['tone']} vel {n['vel']}")
        ref = None
        for f, x in data.items():
            o = ons[f][k]
            g = env(x, o + int(0.3 * SR), o + int(0.9 * SR))
            head = [env(x, o + i, o + i + 20) / g for i in range(0, 80, 20)]
            # 離鍵: 鳴り始めの 1.0 s 後から 5 ms ごとの RMS
            off = o + SR
            w = 160; t = np.arange(0, int(2.5 * SR), w)
            r = np.array([env(x, off + a, off + a + w) for a in t]) / g
            cross = []
            for lv in (-20, -40, -60, -80, -100):
                idx = np.nonzero(db(r) < lv)[0]
                cross.append(f'{t[idx[0]] / SR * 1000:6.1f}' if len(idx) else '   ---')
            print(f"  {f.split('/')[-1]:10s} 頭 {o/SR:7.3f} s 保持 {db(g):6.1f} dBFS  頭 0-80 標本 (保持比) {' '.join(f'{h:5.2f}' for h in head)}  離鍵から ms (-20/-40/-60/-80/-100 dB) {' '.join(cross)}")

