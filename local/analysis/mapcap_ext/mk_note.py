#!/usr/bin/env python3
"""A01 に CC#0 = 0 / CC#32 = LSB / PC 0 を送り、鍵 60 を 1 s 鳴らす SMF (第 117 回、実機で機種の上限を音で確かめる)。
    local/venv/bin/python local/analysis/mapcap_ext/mk_note.py OUT.mid LSB"""
import struct, sys
lsb = int(sys.argv[2])
ev = [(0, [0xb0, 0, 0]), (0, [0xb0, 32, lsb]), (48, [0xc0, 0]), (480, [0x90, 60, 100]), (960, [0x80, 60, 0]), (480, [0xb0, 123, 0])]
def vlq(v):
    b = [v & 0x7f]; v >>= 7
    while v: b.insert(0, (v & 0x7f) | 0x80); v >>= 7
    return bytes(b)
trk = b''.join(vlq(d) + bytes(m) for d, m in ev) + b'\x00\xff\x2f\x00'
open(sys.argv[1], 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480) + b'MTrk' + struct.pack('>I', len(trk)) + trk)
