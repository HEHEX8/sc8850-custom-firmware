# SMF を読んで、ポートとチャンネルごとの音符 (打鍵・離鍵の時刻) と、CC・プログラム・SysEx を出す (2026-12-19、離鍵がぶつ切りの調べ)
#   python3 smfnotes.py 曲.mid [ポート文字 チャンネル ...]   例: A 3 A 8
import sys, struct
def read(path):
    d = open(path, 'rb').read()
    fmt, ntr, div = struct.unpack('>HHH', d[8:14]); i = 14; evs = []
    for tr in range(ntr):
        assert d[i:i+4] == b'MTrk'; n = struct.unpack('>I', d[i+4:i+8])[0]; j = i + 8; end = j + n; i = end
        t = 0; run = 0; port = 0
        def vlq():
            nonlocal j
            v = 0
            while True:
                c = d[j]; j += 1; v = v << 7 | c & 0x7f
                if not c & 0x80: return v
        while j < end:
            t += vlq(); s = d[j]
            if s == 0xFF:
                ty = d[j+1]; j += 2; L = vlq(); data = d[j:j+L]; j += L
                if ty == 0x21: port = data[0]
                evs.append((t, tr, port, 'meta', ty, data))
                if ty == 0x2F: break
            elif s in (0xF0, 0xF7):
                j += 1; L = vlq(); evs.append((t, tr, port, 'sysex', s, d[j:j+L])); j += L
            else:
                if s & 0x80: run = s; j += 1
                k = 1 if run >> 4 in (0xC, 0xD) else 2
                evs.append((t, tr, port, 'ch', run, d[j:j+k])); j += k
    evs.sort(key=lambda e: (e[0], e[1]))
    # テンポで秒に
    tempo = 500000; last = 0; sec = 0.0; out = []
    for e in evs:
        sec += (e[0] - last) * tempo / 1e6 / div; last = e[0]
        if e[3] == 'meta' and e[4] == 0x51: tempo = int.from_bytes(e[5], 'big')
        out.append((sec,) + e)
    return out
if __name__ == '__main__':
    ev = read(sys.argv[1])
    want = [(sys.argv[k], int(sys.argv[k+1])) for k in range(2, len(sys.argv), 2)]
    used = {}
    for e in ev:
        if e[4] == 'ch' and e[5] >> 4 == 9 and e[6][1]:
            key = ('ABCD'[e[3] % 4], (e[5] & 15) + 1); used[key] = used.get(key, 0) + 1
    print('長さ %.1f 秒' % ev[-1][0], ' 音符の数:', {f'{p}{c:02d}': n for (p, c), n in sorted(used.items())})
    for p, c in want:
        print(f'--- {p}{c:02d}')
        on = {}
        for e in ev:
            if e[4] != 'ch' or 'ABCD'[e[3] % 4] != p or (e[5] & 15) + 1 != c: continue
            st = e[5] >> 4
            if st == 9 and e[6][1]: on.setdefault(e[6][0], []).append(e[0])
            elif st == 8 or (st == 9 and not e[6][1]):
                if on.get(e[6][0]):
                    t0 = on[e[6][0]].pop(0); print(f'  音 {e[6][0]:3d} {t0:8.3f}〜{e[0]:8.3f} 長さ {e[0]-t0:6.3f}')
            else:
                print(f'  {e[0]:8.3f} {e[5]:02X} {e[6].hex(" ")}')
