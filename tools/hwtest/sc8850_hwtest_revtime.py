#!/usr/bin/env python3
"""Hardware test for bug candidate #13 (GS Reverb Time saturates at 108): an SMF that plays one
woodblock hit into Reverb Hall 2 (level 127, send 127, no chorus) at Reverb Time 64, 100, 108, 116,
127, 6 s apart; and the decay measurement for a recording of it.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_revtime.py make OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_revtime.py measure REC.wav [REC2.wav ...]

Expected (firmware: loop gain = Reverb Time x 3.5, capped at 379): 108, 116 and 127 decay alike,
64 and 100 faster.
"""
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_debug_entry import GS_RESET, smf  # noqa: E402
from sc8850_efx_tables import gs  # noqa: E402

TIMES = (64, 100, 108, 116, 127)
START, GAP = 2.0, 6.0


def sx(line):
    return bytes.fromhex(line[5:])


def events():
    ev = [(0.0, GS_RESET)]
    t = 0.5
    for m in ('b0 00 00', 'b0 20 00', 'c0 73', 'b0 5b 7f', 'b0 5d 00'):
        ev.append((t, bytes.fromhex(m)))
        t += 0.02
    for a, v in ((0x400130, 4), (0x400133, 127)):
        ev.append((t, sx(gs(a, [v]))))
        t += 0.05
    for k, rt in enumerate(TIMES):
        at = START + k * GAP
        ev += [(at - 0.8, sx(gs(0x400134, [rt]))), (at, bytes.fromhex('90 48 7f')), (at + 0.05, bytes.fromhex('80 48 00'))]
    return ev


def load_wav(p):
    b = open(p, 'rb').read()
    o, fmt, data = 12, None, None
    while o < len(b) - 8:
        cid, n = b[o:o + 4], struct.unpack('<I', b[o + 4:o + 8])[0]
        if cid == b'fmt ':
            fmt = b[o + 8:o + 8 + n]
        elif cid == b'data':
            data = b[o + 8:o + 8 + n]
        o += 8 + n + (n & 1)
    tag, ch, sr, _, _, bits = struct.unpack('<HHIIHH', fmt[:16])
    isfloat = tag == 3 or (tag == 0xfffe and struct.unpack('<H', fmt[24:26])[0] == 3)
    if isfloat:
        a = np.frombuffer(data, np.float32 if bits == 32 else np.float64).astype(float)
    elif bits == 16:
        a = np.frombuffer(data, np.int16) / 32768
    elif bits == 24:
        x = np.frombuffer(data, np.uint8)[:len(data) // 3 * 3].reshape(-1, 3).astype(np.int32)
        a = ((x[:, 0] | (x[:, 1] << 8) | (x[:, 2] << 16)) << 8 >> 8) / 8388608.0
    else:
        a = np.frombuffer(data, np.int32) / 2 ** 31
    return a[:len(a) // ch * ch].reshape(-1, ch), sr


def measure(path):
    a, sr = load_wav(path)
    x = np.sqrt((a ** 2).mean(axis=1))
    win = int(sr * 0.05)
    env = np.sqrt(np.convolve(x ** 2, np.ones(win) / win, 'same'))
    db = 20 * np.log10(np.maximum(env, 1e-9))
    # hits: the loudest onsets, GAP apart
    hits, i = [], 0
    thr = db.max() - 20
    while i < len(db):
        if db[i] > thr:
            hits.append(i)
            i += int(sr * (GAP - 1))
        else:
            i += 1
    print(path.split('/')[-1], f'{len(hits)} hits')
    for k, h in enumerate(hits[:len(TIMES)]):
        seg = db[h:h + int(sr * (GAP - 0.5))]
        peak = seg.max()
        # decay slope over the tail between -15 and -45 dB re the peak (reverb only, the dry hit is short)
        t = np.arange(len(seg)) / sr
        sel = (seg < peak - 15) & (seg > peak - 45) & (t > 0.15)
        slope = np.polyfit(t[sel], seg[sel], 1)[0] if sel.sum() > 10 else float('nan')
        rt60 = -60 / slope if slope < 0 else float('nan')
        def level_at(s):
            j = int(s * sr)
            return seg[j] - peak if j < len(seg) else float('nan')
        print(f'  Reverb Time {TIMES[k]:3d}: decay {slope:6.1f} dB/s (RT60 {rt60:4.2f} s), level at 1 s {level_at(1):6.1f} dB, at 2 s {level_at(2):6.1f} dB')


def main():
    if sys.argv[1] == 'make':
        out = sys.argv[2]
        os.makedirs(out, exist_ok=True)
        open(os.path.join(out, 'SC8850_REVERB_TIME.mid'), 'wb').write(smf(events(), 'Reverb Time 64/100/108/116/127'))
    else:
        for p in sys.argv[2:]:
            measure(p)


if __name__ == '__main__':
    main()
