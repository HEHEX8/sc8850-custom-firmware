# SMF から 1 パートだけ残す (SysEx・メタはそのまま、チャンネルの出来事はそのポートのそのチャンネルだけ。2026-12-19)
#   python3 solo.py IN.mid OUT.mid A 3 [--to 秒]     パート文字に ALL を渡すと全パート (切り出しだけ)
#   --to: その秒までで切り、切った所で全チャンネルに All Sound Off (CC 120) と All Notes Off (CC 123)
import os, sys, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import smfnotes
src, dst = sys.argv[1], sys.argv[2]
P = None if sys.argv[3] == 'ALL' else 'ABCD'.index(sys.argv[3]); C = int(sys.argv[4]) - 1
limit = None
if '--to' in sys.argv:
    sec = float(sys.argv[sys.argv.index('--to') + 1])
    limit = min((e[1] for e in smfnotes.read(src) if e[0] >= sec), default=None)   # その秒の拍の位置 (全トラック共通)
d = open(src, 'rb').read(); fmt, ntr, div = struct.unpack('>HHH', d[8:14]); i = 14; out = []
def vl(v):
    b = [v & 0x7f]; v >>= 7
    while v: b.insert(0, v & 0x7f | 0x80); v >>= 7
    return bytes(b)
for _ in range(ntr):
    n = struct.unpack('>I', d[i+4:i+8])[0]; j = i + 8; end = j + n; i = end
    t = 0; last = 0; run = 0; port = 0; trk = bytearray()
    def vlq():
        global j
        v = 0
        while True:
            c = d[j]; j += 1; v = v << 7 | c & 0x7f
            if not c & 0x80: return v
    while j < end:
        t += vlq(); s = d[j]; st = j
        if limit is not None and t >= limit:
            break
        if s == 0xFF:
            ty = d[j+1]; j += 2; L = vlq(); data = d[j:j+L]; j += L
            if ty == 0x21: port = data[0]
            raw = d[st:j]; keep = True
        elif s in (0xF0, 0xF7):
            j += 1; L = vlq(); j += L; raw = d[st:j]; keep = True
        else:
            if s & 0x80: run = s; j += 1
            k = 1 if run >> 4 in (0xC, 0xD) else 2
            raw = bytes([run]) + d[j:j+k]; j += k
            keep = P is None or (port % 4 == P and run & 15 == C)
        if keep:
            trk += vl(t - last) + raw; last = t
    if limit is not None:
        for ch in range(16):
            trk += vl(max(0, limit - last)) + bytes([0xB0 | ch, 120, 0]) + b'\x00' + bytes([0xB0 | ch, 123, 0]); last = max(last, limit)
    trk += b'\x00\xff\x2f\x00'
    out.append(b'MTrk' + struct.pack('>I', len(trk)) + trk)
open(dst, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, fmt, len(out), div) + b''.join(out))
