#!/usr/bin/env python3
"""#43: XG の Part Mode (08 nn 07) やキットの選び直しで、ドラム・セットアップの編集が初期値に戻るかを、MU1000 (XG の本家) と SC-8850 で同時に録って比べる (2026-12-16)。
local/analysis/xg_calib/dual.py を使う (MU1000 は SD-90 経由)。試しごとに XG On、編集 (Pitch Coarse +12) → 1 打 → 操作 → 1 打。前後の差が大きいほど編集が消えた。
    local/venv/bin/python local/analysis/bugcheck/b43_mu.py"""
import os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'xg_calib'))
import dual as D
SLOT = 2.5
def x(a, v): return D.xg(a, v)
# (名前, 編集の前の準備, 編集, 打つチャンネル, 操作)
CASES = [
    ('対照 (操作なし)',              [], [x((0x30, 0x26, 0x00), 0x4c)], 9, []),
    ('ch2 を DRUM に',               [], [x((0x30, 0x26, 0x00), 0x4c)], 9, [x((0x08, 0x01, 0x07), 1)]),
    ('ch2 を DRUMS1 に',             [], [x((0x30, 0x26, 0x00), 0x4c)], 9, [x((0x08, 0x01, 0x07), 2)]),
    ('ch2 を DRUMS2 に (別の組)',    [], [x((0x30, 0x26, 0x00), 0x4c)], 9, [x((0x08, 0x01, 0x07), 3)]),
    ('ch2=DRUMS2、ch3 も DRUMS2 に', [x((0x08, 0x01, 0x07), 3)], [x((0x31, 0x26, 0x00), 0x4c)], 1, [x((0x08, 0x02, 0x07), 3)]),
    ('ch10 のキットを同じ PC で',    [], [x((0x30, 0x26, 0x00), 0x4c)], 9, [bytes.fromhex('c9 00')]),
    ('ch10 のキットを別の PC に',    [], [x((0x30, 0x26, 0x00), 0x4c)], 9, [bytes.fromhex('c9 19')]),
]
def events():
    ev = []
    for k, (name, pre, edit, ch, op) in enumerate(CASES):
        t = k * SLOT
        ev += [(t, D.XG_ON)] + [(t + 0.4 + 0.02 * j, m) for j, m in enumerate(pre)]
        ev += [(t + 0.55, bytes([0xb0 | ch, 0x5b, 0])), (t + 0.56, bytes([0xb0 | ch, 0x5d, 0])), (t + 0.57, bytes([0xb0 | ch, 0x5e, 0]))]
        ev += [(t + 0.6 + 0.02 * j, m) for j, m in enumerate(edit)]
        ev += [(t + 0.8, bytes([0x90 | ch, 38, 100])), (t + 1.0, bytes([0x80 | ch, 38, 0]))]
        ev += [(t + 1.3 + 0.02 * j, m) for j, m in enumerate(op)]
        ev += [(t + 1.6, bytes([0x90 | ch, 38, 100])), (t + 1.8, bytes([0x80 | ch, 38, 0]))]
    return ev
def head(a, t):
    lo = max(int((t - 0.05) * 32000), 0); seg = np.abs(a[lo:lo + 12000]).max(1); k = np.nonzero(seg > 10 ** (-50 / 20))[0]
    return lo + (int(k[0]) if len(k) else 1600)
def pitch(y):
    y = y.mean(1) * np.hanning(len(y)); s = np.abs(np.fft.rfft(y, 1 << 17)); f = np.fft.rfftfreq(1 << 17, 1 / 32000)
    lo, hi = np.searchsorted(f, 80), np.searchsorted(f, 2000); return f[lo + int(np.argmax(s[lo:hi]))]
def report(rec, base=0.42):
    for dev, a in rec.items():
        print(f'== {"MU1000" if dev == "mu" else "SC-8850"} (1 打目 / 2 打目の一番強い成分 Hz、波形の差 dB)')
        for k, (name, *_ ) in enumerate(CASES):
            t = base + k * SLOT   # MARK の頭からの時刻 (dual.run は events を MARK の 0.4 s 後から置き、mark_start は頭の 0.02 s 前から)
            i, j = head(a, t + 0.8), head(a, t + 1.6)
            p, q = a[i:i + 4000], a[j:j + 4000]
            d = 20 * np.log10(np.sqrt(((p - q) ** 2).mean()) / (np.sqrt((p ** 2).mean()) + 1e-20) + 1e-12)
            print(f'  {name:28s} {pitch(p):7.1f} / {pitch(q):7.1f} Hz   差 {d:6.1f} dB')
if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'emu':          # エミュだけ (BUGCHECK_ROMS の像)。曲の頭 0.3 s から
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import common as C
        T = C.Track(port=0)
        for t, m in events(): T.at(0.3 + t, m)
        mid = os.path.join(C.W, 'b43_emu.mid'); C.write_smf(mid, [T])
        x = C.render_emu(mid, os.path.join(C.W, 'b43_emu.npy'), C.ROMS153).astype(float).reshape(-1, 2)
        report({'sc': x}, base=0.3)
    elif len(sys.argv) > 1 and sys.argv[1] == 'again':        # 録り直さずに、前の録音を測り直す
        report({dev: D.mark_start(D.load(f'{D.OUT}/b43_mu_{dev}.wav')[int((1.5 + 0.6 - 0.3) * 32000):]) for dev in ('mu', 'sc')})
    else:
        report(D.run('b43_mu', events(), len(CASES) * SLOT))
