#!/usr/bin/env python3
"""SC-8850 の MIDI のアップデーター (erase.mid + p0000.mid .. p0015.mid) を、内蔵 (SH7016) の起動 ROM のアップデーター (0x33d8)
が受け取るとおりに解き、1 MiB のプログラムのフラッシュの像にする。

    local/venv/bin/python tools/firmware/sc8850_updater.py DIR OUT.bin [--compare sc8850_program.bin]

電源投入時のキー [F2][EDIT][EXIT][MUTE] で "Program Updater" が始まる ([F3][EDIT][EXIT][MUTE]: "Parameter")。
erase.mid は、起動 ROM が確かめる鍵を外すメッセージ (0x32be):
    F0 41 10 45 00 12 7F 01 00 00 00 00 01 00 7F F7
データのファイルは、デバイス 00、モデル 45 00 への DT1 のメッセージを運ぶ:
    F0 41 00 45 00 12 a3 a2 a1 a0 <packed data> sum F7
番地 = a3 << 21 | a2 << 14 | a1 << 7 | a0、バスの番地 (0x200000-0x2FFFFF = プログラムのフラッシュ)。
データは 8 バイトの組: 次の 7 バイトのビット 7 を運ぶ 1 バイト (バイト k にはビット k)、次にその 7
バイトの下位 7 ビット (起動 ROM 0x3392)。詰めた 256 バイト = メッセージ 1 つにデータ 224 バイト。Roland の
チェックサムは番地 + 詰めたデータにかかる。
"""
import argparse
import glob
import hashlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from smf_to_xptrace import events  # noqa: E402


def unpack(b):
    out = bytearray()
    for i in range(0, len(b), 8):
        h = b[i]
        for k, x in enumerate(b[i + 1:i + 8]):
            out.append(x | (((h >> k) & 1) << 7))
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('dir')
    ap.add_argument('out')
    ap.add_argument('--compare')
    a = ap.parse_args()
    img = bytearray(b'\xff' * 0x100000)
    covered, bad, n, last_t, gaps = 0, 0, 0, None, []
    for f in sorted(glob.glob(os.path.join(a.dir, 'p*.mid'))):
        evs, tempos, div = events(f)
        for t, m, _ in evs:
            if m[0] != 0xf0:
                continue
            n += 1
            bad += (sum(m[6:-1]) & 0x7f) != 0
            r = m[6:10]
            addr = ((r[0] << 21) | (r[1] << 14) | (r[2] << 7) | r[3]) - 0x200000
            d = unpack(m[10:-2])
            img[addr:addr + len(d)] = d
            covered += len(d)
            sec = t * tempos[0][1] / div / 1e6
            if last_t is not None and sec > last_t:
                gaps.append(sec - last_t)
            last_t = sec
        last_t = None
    open(a.out, 'wb').write(img)
    print(f'メッセージ {n} 個、チェックサムの誤り {bad} 個、{covered} バイト、md5 {hashlib.md5(img).hexdigest()}')
    if gaps:
        print(f'メッセージの間隔: 最小 {min(gaps) * 1000:.0f} ms、中央値 {sorted(gaps)[len(gaps) // 2] * 1000:.0f} ms')
    if a.compare:
        ref = open(a.compare, 'rb').read()
        print('違うバイトの数 (比べる相手と):', a.compare, sum(1 for x, y in zip(ref, img) if x != y))


if __name__ == '__main__':
    main()
