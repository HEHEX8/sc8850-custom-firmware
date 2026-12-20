#!/usr/bin/env python3
"""フラッシュの像から、SC-8850 の MIDI のアップデーターのファイル (Roland のアップデーターの形式、tools/firmware/sc8850_updater.py) を
作る: 64 KiB のブロックごとに SMF 1 つ、DT1 のメッセージ 1 つにデータ 224 バイト、125 ms ごとにメッセージ 1 つ。
エミュ専用: ここのものは実機で試していない。

    local/venv/bin/python tools/custom/sc8850_make_updater.py IMAGE.bin OUTDIR --device program|data [--fix-checksum] [--skip-ff]

device program: 1 MiB のプログラムのフラッシュ (バス 0x200000)。[F2][EDIT][EXIT][MUTE] で始める;
device data:    2 MiB のデータのフラッシュ (バス 0xd00000)。[F3][EDIT][EXIT][MUTE] で始める。
先に erase.mid (鍵を外すメッセージ、どちらでも同じ) を送り、次にブロックのファイルを順に送る。
--skip-ff は、224 バイトがすべて FF のメッセージを抜く (起動 ROM はメッセージをそれぞれの番地に書き、
消したフラッシュはもともと FF と読める。内蔵 ROM 0x34fa-0x3584)。
--fix-checksum は、像の最後の 16 ビットの語を、残りの語の和に書き換える。起動 ROM の
アップデーターが最後のブロックの後でそれを確かめる (内蔵 ROM 0x30d8)。
"""
import argparse
import os
import struct

BASES = {'program': 0x200000, 'data': 0xd00000}


def vlq(n):
    out = [n & 0x7f]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7f))
        n >>= 7
    return bytes(out)


def pack(d):
    out = bytearray()
    for i in range(0, len(d), 7):
        g = d[i:i + 7]
        h = 0
        for k, x in enumerate(g):
            h |= ((x >> 7) & 1) << k
        out.append(h)
        out += bytes(x & 0x7f for x in g)
    return bytes(out)


def message(addr, data):
    a = bytes([(addr >> 21) & 0x7f, (addr >> 14) & 0x7f, (addr >> 7) & 0x7f, addr & 0x7f])
    core = a + pack(data)
    return bytes([0xf0, 0x41, 0x00, 0x45, 0x00, 0x12]) + core + bytes([(-sum(core)) & 0x7f, 0xf7])


def smf(events, div):
    """events: すでに SMF の事象の形になった [(delta, バイト列)]。"""
    trk = b''.join(vlq(d) + e for d, e in events) + b'\x00\xff\x2f\x00'
    return b'MThd' + struct.pack('>IHHH', 6, 0, 1, div) + b'MTrk' + struct.pack('>I', len(trk)) + trk


def text(s):
    b = s.encode('ascii')
    return b'\xff\x01' + vlq(len(b)) + b


def build(img, base, outdir, skip_ff=False):
    os.makedirs(outdir, exist_ok=True)
    head = [(0, b'\xff\x58\x04\x04\x02\x18\x08'), (0, b'\xff\x51\x03\x2d\xc6\xc0')]   # 4 分音符 1 つ 3 秒、24 tick: 125 ms
    files = []
    for blk in range(len(img) // 0x10000):
        evs = head + [(0, text(f'BLOCK{blk} LODING'))]
        for off in range(blk * 0x10000, (blk + 1) * 0x10000, 224):
            d = img[off:min(off + 224, (blk + 1) * 0x10000)]
            # 起動 ROM はまずフラッシュ全体を消し、最後の番地で終わるメッセージの後で止まる。
            # なので、すべて FF のメッセージ (最後のもの以外) は何も変えず、抜いてよい
            if skip_ff and d == b'\xff' * len(d) and off + len(d) < len(img):
                continue
            m = message(base + off, d)
            evs.append((1, b'\xf0' + vlq(len(m) - 1) + m[1:]))
        word_sum = sum(struct.unpack(f'>{0x8000}H', img[blk * 0x10000:(blk + 1) * 0x10000])) & 0xffff
        evs.append((1, text(f'CHECK SUM = {word_sum:04X}')))
        path = os.path.join(outdir, f'p{blk:04d}.mid')
        open(path, 'wb').write(smf(evs, 24))
        files.append(path)
    unlock = bytes.fromhex('F041104500127F01000000000100 7FF7'.replace(' ', ''))
    open(os.path.join(outdir, 'erase.mid'), 'wb').write(
        smf([(0, b'\xff\x58\x04\x04\x02\x18\x08'), (0, b'\xff\x51\x03\x07\xa1\x20'), (24, b'\xf0' + vlq(len(unlock) - 1) + unlock[1:])], 96))
    return files


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('image')
    ap.add_argument('outdir')
    ap.add_argument('--device', choices=BASES, required=True)
    ap.add_argument('--fix-checksum', action='store_true')
    ap.add_argument('--skip-ff', action='store_true', help='すべて FF のメッセージを抜く (約 17%% 短くなる)')
    a = ap.parse_args()
    img = bytearray(open(a.image, 'rb').read())
    if a.fix_checksum:
        s = sum(struct.unpack(f'>{len(img) // 2 - 1}H', img[:-2])) & 0xffff
        img[-2:] = struct.pack('>H', s)
    files = build(bytes(img), BASES[a.device], a.outdir, a.skip_ff)
    print(f'ブロックのファイル {len(files)} 個 + erase.mid を {a.outdir} に書いた')


if __name__ == '__main__':
    main()
