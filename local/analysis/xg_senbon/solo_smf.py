#!/usr/bin/env python3
"""指定したチャンネルのノートだけを残した SMF (形式 0) を書く。ほかのメッセージ (設定、テンポ) は残す (第 110 回、MU1000 で鳴らす用)。

    local/venv/bin/python local/analysis/xg_senbon/solo_smf.py IN.mid OUT.mid CH[,CH...]
"""
import os
import struct
import sys

sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools')
import toolpath  # noqa: E402,F401
import smf_to_xptrace as S  # noqa: E402


def vlq(n):
    out = [n & 0x7f]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7f))
        n >>= 7
    return bytes(out)


src, dst, chs = sys.argv[1], sys.argv[2], {int(c) - 1 for c in sys.argv[3].split(',')}
evs, tempos, div = S.events(src)
evs = [(t, m) for t, m, p in evs if not (m[0] & 0xe0 == 0x80 and (m[0] & 15) not in chs)]
allev = sorted([(t, 0, bytes([0xff, 0x51, 3]) + tp.to_bytes(3, 'big')) for t, tp in tempos] + [(t, 1, m) for t, m in evs], key=lambda e: (e[0], e[1]))
trk, last = bytearray(), 0
for t, _, m in allev:
    trk += vlq(t - last)
    last = t
    if m[0] == 0xf0:
        trk += b'\xf0' + vlq(len(m) - 1) + m[1:]
    else:
        trk += m
trk += b'\x00\xff\x2f\x00'
open(dst, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, div) + b'MTrk' + struct.pack('>I', len(trk)) + trk)
print(dst, len(allev), 'events')
