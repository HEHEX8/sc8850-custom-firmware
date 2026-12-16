#!/usr/bin/env python3
"""Decodes the SC-8850 MIDI updater (erase.mid + p0000.mid .. p0015.mid) into the 1 MiB program
flash image, the way the internal (SH7016) boot ROM's updater (0x33d8) takes it.

    local/venv/bin/python tools/firmware/sc8850_updater.py DIR OUT.bin [--compare sc8850_program.bin]

Power-on keys [F2][EDIT][EXIT][MUTE] start "Program Updater" ([F3][EDIT][EXIT][MUTE]: "Parameter").
erase.mid is the unlock message the boot ROM checks (0x32be):
    F0 41 10 45 00 12 7F 01 00 00 00 00 01 00 7F F7
The data files carry DT1 messages to device 00, model 45 00:
    F0 41 00 45 00 12 a3 a2 a1 a0 <packed data> sum F7
address = a3 << 21 | a2 << 14 | a1 << 7 | a0, the bus address (0x200000-0x2FFFFF = program flash);
data in groups of 8: a byte carrying bit 7 of the next seven (bit k for byte k), then the seven
bytes' low 7 bits (boot ROM 0x3392); 256 packed bytes = 224 data bytes per message. Roland
checksum over address + packed data.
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
    print(f'{n} messages, {bad} bad checksums, {covered} bytes, md5 {hashlib.md5(img).hexdigest()}')
    if gaps:
        print(f'message spacing: min {min(gaps) * 1000:.0f} ms, median {sorted(gaps)[len(gaps) // 2] * 1000:.0f} ms')
    if a.compare:
        ref = open(a.compare, 'rb').read()
        print('differing bytes vs', a.compare, sum(1 for x, y in zip(ref, img) if x != y))


if __name__ == '__main__':
    main()
