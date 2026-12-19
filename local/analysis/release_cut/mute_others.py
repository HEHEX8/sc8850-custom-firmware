# SOLO の代わり: 指定のパート以外の CC 7 / CC 11 を 0 に置き換え、GS リセットの直後にも 0 を入れる (音符は残すのでボイスは使う。2026-12-19)
#   python3 mute_others.py IN.mid OUT.mid A 3
import sys, struct
src, dst, P, C = sys.argv[1], sys.argv[2], 'ABCD'.index(sys.argv[3]), int(sys.argv[4]) - 1
d = open(src, 'rb').read(); fmt, ntr, div = struct.unpack('>HHH', d[8:14]); i = 14; out = []
def vl(v):
    b = [v & 0x7f]; v >>= 7
    while v: b.insert(0, v & 0x7f | 0x80); v >>= 7
    return bytes(b)
for _ in range(ntr):
    n = struct.unpack('>I', d[i+4:i+8])[0]; j = i + 8; end = j + n; i = end
    t = 0; last = 0; run = 0; port = 0; trk = bytearray(); chans = set()
    def vlq():
        global j
        v = 0
        while True:
            c = d[j]; j += 1; v = v << 7 | c & 0x7f
            if not c & 0x80: return v
    while j < end:
        t += vlq(); s = d[j]; st = j
        if s == 0xFF:
            ty = d[j+1]; j += 2; L = vlq(); data = d[j:j+L]; j += L
            if ty == 0x21: port = data[0]
            raw = d[st:j]
        elif s in (0xF0, 0xF7):
            j += 1; L = vlq(); j += L; raw = d[st:j]
        else:
            if s & 0x80: run = s; j += 1
            k = 1 if run >> 4 in (0xC, 0xD) else 2
            raw = bytes([run]) + d[j:j+k]; j += k
            other = not (port % 4 == P and run & 15 == C)
            if other and run >> 4 == 0xB and raw[1] in (7, 11):
                raw = raw[:2] + b'\x00'
        trk += vl(t - last) + raw; last = t
    out.append(b'MTrk' + struct.pack('>I', len(trk)) + trk)
open(dst, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, fmt, len(out), div) + b''.join(out))
