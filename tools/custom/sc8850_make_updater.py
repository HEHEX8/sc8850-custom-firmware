#!/usr/bin/env python3
"""Builds SC-8850 MIDI updater files (the format of the Roland updater, tools/firmware/sc8850_updater.py)
from a flash image: one SMF per 64 KiB block, 224 data bytes per DT1 message, one message per
125 ms. For the emulator only: nothing here has been tried on a real module.

    local/venv/bin/python tools/custom/sc8850_make_updater.py IMAGE.bin OUTDIR --device program|data [--fix-checksum] [--skip-ff]

device program: the 1 MiB program flash (bus 0x200000), started with [F2][EDIT][EXIT][MUTE];
device data:    the 2 MiB data flash (bus 0xd00000), started with [F3][EDIT][EXIT][MUTE].
Send erase.mid (the unlock message, the same for both) first, then the block files in order.
--skip-ff leaves out the messages whose 224 bytes are all FF (the boot ROM writes each message at its own
address and erased flash already reads FF; internal ROM 0x34fa-0x3584).
--fix-checksum rewrites the image's last 16-bit word to the word sum of the rest, which the boot
ROM's updater checks after the last block (internal ROM 0x30d8).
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
    """events: [(delta, bytes)] already in SMF event form."""
    trk = b''.join(vlq(d) + e for d, e in events) + b'\x00\xff\x2f\x00'
    return b'MThd' + struct.pack('>IHHH', 6, 0, 1, div) + b'MTrk' + struct.pack('>I', len(trk)) + trk


def text(s):
    b = s.encode('ascii')
    return b'\xff\x01' + vlq(len(b)) + b


def build(img, base, outdir, skip_ff=False):
    os.makedirs(outdir, exist_ok=True)
    head = [(0, b'\xff\x58\x04\x04\x02\x18\x08'), (0, b'\xff\x51\x03\x2d\xc6\xc0')]   # 3 s per quarter, 24 ticks: 125 ms
    files = []
    for blk in range(len(img) // 0x10000):
        evs = head + [(0, text(f'BLOCK{blk} LODING'))]
        for off in range(blk * 0x10000, (blk + 1) * 0x10000, 224):
            d = img[off:min(off + 224, (blk + 1) * 0x10000)]
            # the boot ROM erases the whole flash first and stops after the message that ends at the last
            # address, so an all-FF message (other than the last) changes nothing and can be left out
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
    ap.add_argument('--skip-ff', action='store_true', help='leave out the all-FF messages (about 17%% shorter)')
    a = ap.parse_args()
    img = bytearray(open(a.image, 'rb').read())
    if a.fix_checksum:
        s = sum(struct.unpack(f'>{len(img) // 2 - 1}H', img[:-2])) & 0xffff
        img[-2:] = struct.pack('>H', s)
    files = build(bytes(img), BASES[a.device], a.outdir, a.skip_ff)
    print(f'{len(files)} block files + erase.mid in {a.outdir}')


if __name__ == '__main__':
    main()
