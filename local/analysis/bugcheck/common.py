#!/usr/bin/env python3
"""未検証の不具合候補を実機で確かめるための共通の部品 (2026-12-16、#5 / #21 / #39 / #42)。
- SMF を組む (トラックごとにポート FF 21 を付けられる)
- 同じ SMF をエミュ (tools/common/smf_to_xptrace.py、像は SC8850_ROMS) と実機 (tools/hwtest/sc8850_hwrec.py) で鳴らし、work/ に .npy で置く
- 無音 (デジタルの 0) で区切った音の塊を返す"""
import os, struct, subprocess
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
PY = os.path.join(ROOT, 'local', 'venv', 'bin', 'python')
W = os.path.join(HERE, 'work')
SR = 32000
TPQ = 480          # 120 BPM で 1 拍 0.5 s、1 tick ≈ 1.04 ms
def sec(s):
    return int(round(s * 2 * TPQ))
def vlq(v):
    b = [v & 0x7f]; v >>= 7
    while v: b.insert(0, (v & 0x7f) | 0x80); v >>= 7
    return bytes(b)
def gs(addr, data, dev=0x10, model=0x42):
    body = bytes(addr) + bytes(data)
    return bytes([0xf0, 0x41, dev, model, 0x12]) + body + bytes([(-sum(body)) & 0x7f, 0xf7])
GSRESET = gs([0x40, 0, 0x7f], [0])
DRY = [gs([0x40, 1, 0x33], [0]), gs([0x40, 1, 0x3a], [0]), gs([0x40, 1, 0x58], [0])]   # リバーブ・コーラス・ディレイを 0 (無音がデジタルの 0 になる)
class Track:
    """絶対時刻 (秒) で出来事を足す。port = 0〜3 (Part A〜D)"""
    def __init__(self, port=None):
        self.ev = []; self.port = port
    def at(self, t, msg):
        self.ev.append((sec(t), bytes(msg))); return self
    def bytes(self):
        out = b''; last = 0
        if self.port is not None:
            out += b'\x00\xff\x21\x01' + bytes([self.port])
        for t, m in sorted(self.ev, key=lambda e: e[0]):
            if m[0] == 0xf0:
                m = b'\xf0' + vlq(len(m) - 1) + m[1:]
            out += vlq(t - last) + m; last = t
        return out + b'\x00\xff\x2f\x00'
def write_smf(path, tracks):
    data = b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks), TPQ)
    for tr in tracks:
        b = tr.bytes(); data += b'MTrk' + struct.pack('>I', len(b)) + b
    open(path, 'wb').write(data)
def render_emu(mid, out, roms=None, tail=2):
    env = dict(os.environ)
    if roms: env['SC8850_ROMS'] = roms
    subprocess.run([PY, os.path.join(ROOT, 'tools/common/smf_to_xptrace.py'), mid, out, '--tail', str(tail)], check=True, env=env, capture_output=True)
    return np.load(out).astype(float)
def render_hw(mid, out, seconds):
    subprocess.run([PY, os.path.join(ROOT, 'tools/hwtest/sc8850_hwrec.py'), mid, out, str(seconds)], check=True, capture_output=True)
    return np.load(out).astype(float).reshape(-1, 2)
def chunks(x, gap=0.3, min_len=0.05):
    """デジタルの 0 が gap 秒以上続くところで区切った (始め, 終わり) の標本の組"""
    m = np.abs(x).max(1) > 0; nz = np.nonzero(m)[0]
    if not len(nz): return []
    cut = np.nonzero(np.diff(nz) > gap * SR)[0]
    st = [nz[0]] + list(nz[cut + 1]); en = list(nz[cut]) + [nz[-1]]
    return [(a, b + 1) for a, b in zip(st, en) if b - a > min_len * SR]
def first_onset(x, floor=-70):
    """音量が floor dBFS を超える最初の塊の頭 (モードの切り替えなどの小さな雑音を飛ばす)"""
    for a, b in chunks(x, min_len=0.0):
        if db(x[a:b]) > floor: return a
    return None
def f0(x, lo=200, hi=2000):
    """音の高さ (Hz): 窓をかけた FFT の最大の山を、放物線で補間"""
    y = x.mean(1) if x.ndim == 2 else x
    y = (y - y.mean()) * np.hanning(len(y)); n = 1 << 20
    s = np.abs(np.fft.rfft(y, n)); fr = np.fft.rfftfreq(n, 1 / SR)
    k0, k1 = np.searchsorted(fr, lo), np.searchsorted(fr, hi); k = k0 + int(np.argmax(s[k0:k1]))
    a, b, c = np.log(s[k - 1:k + 2] + 1e-30); p = 0.5 * (a - c) / (a - 2 * b + c)
    return (k + p) * SR / n
def db(x):
    return 20 * np.log10(np.sqrt((np.asarray(x) ** 2).mean()) + 1e-20)
ROMS153 = os.environ.get('BUGCHECK_ROMS') or os.path.join(ROOT, 'local/analysis/calib_tva/work/roms153')   # BUGCHECK_ROMS で別の像に
