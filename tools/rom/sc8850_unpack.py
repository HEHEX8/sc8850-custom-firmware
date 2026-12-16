#!/usr/bin/env python3
"""Unpacks the SC-8850 wave ROM into playable files: every sample of the data ROM's sample table,
FCE-DPCM-decoded (tools/rom/sc8850_wave.py), as a 24-bit mono WAV with a smpl chunk (root key, loop),
plus index.json (sample -> address, root, loop, the multisamples that use it) and
multisamples.json (key zones).

    local/venv/bin/python tools/rom/sc8850_unpack.py DATA.bin local/rom/unpacked [--rate 32000]

The 18-bit accumulator is written left-aligned in 24 bits (x << 6), so no level is lost. The
samples are stored at 32 kHz. Each sample record carries a fine pitch (+4-5, 0.1 cent, 1024 = 0) the
firmware adds on playback: it corrects the loop length's rounding (single-cycle loops land within
1 cent of the root once it is added), so the raw data at 32 kHz is off by that much (Piano 1: the
data is 4-25 cents sharp). The smpl chunk carries root + fine pitch (unity note and fraction); the
loop's own fine pitch (+14-15, added once the voice enters the loop) has no place in it and is in
index.json only.
"""
import argparse
import json
import os
import re
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_rom import Rom  # noqa: E402
import sc8850_wave  # noqa: E402


def wav24(path, x, rate, root, loop, fine=0.0):
    """x: int array (18-bit signed). loop: (start, end) frame indices inclusive, or None."""
    v = (x.astype(np.int32) << 6)
    b = v.astype('<i4').view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    smpl = b''
    if loop is not None:
        period = round(1e9 / rate)
        # the data sounds -fine cents off the root: unity note + upward fraction of a semitone
        p = root - fine / 100
        unity = int(np.floor(p))
        frac = min(int(round((p - unity) * 2 ** 32)), 2 ** 32 - 1)
        smpl = struct.pack('<4sI9I6I', b'smpl', 36 + 24, 0, 0, period, unity, frac, 0, 0, 1, 0,
                           0, 0, loop[0], loop[1], 0, 0)
    fmt = struct.pack('<4sIHHIIHH', b'fmt ', 16, 1, 1, rate, rate * 3, 3, 24)
    data = struct.pack('<4sI', b'data', len(b)) + b + (b'\0' if len(b) & 1 else b'')
    body = b'WAVE' + fmt + data + smpl
    with open(path, 'wb') as f:
        f.write(struct.pack('<4sI', b'RIFF', len(body)) + body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('data_rom')
    ap.add_argument('out')
    ap.add_argument('--rate', type=int, default=32000)
    a = ap.parse_args()
    rom = Rom(a.data_rom)
    os.makedirs(os.path.join(a.out, 'samples'), exist_ok=True)

    users = {}
    mss = []
    for m in range(rom.ms_count):
        ms = rom.multisample(m)
        mss.append(ms)
        for z in ms['zones']:
            users.setdefault(z['sample'], []).append({'multisample': m, 'name': ms['name'], 'lo': z['lo'], 'hi': z['hi']})

    index, frames = [], 0
    for n in range(rom.sample_count):
        s = rom.sample(n)
        b0 = rom.d[rom.samples_at + n * 22]
        start, end, lp = s['start'] & 0xFFFFFF, s['end'] & 0xFFFFFF, s['loop'] & 0xFFFFFF
        e = {'sample': n, 'bank': b0, 'start': start, 'loop': lp, 'end': end, 'root': s['root'],
             'raw': rom.d[rom.samples_at + n * 22:rom.samples_at + (n + 1) * 22].hex(),
             'usedBy': users.get(n, [])}
        # two MT_VIO2 samples loop back to a little before their start: decode from the earlier
        # address; startFrame says where the note begins
        first = min(start, lp)
        if not (first <= start <= end and lp <= end) or end - first > 0x100000:
            e['skipped'] = 'address range out of order'
            index.append(e)
            continue
        x = sc8850_wave.decode(b0, first, end)
        u = users.get(n)
        tag = re.sub(r'[^A-Za-z0-9.+-]+', '_', u[0]['name']).strip('_') + f"_{u[0]['lo']}-{u[0]['hi']}" if u else 'unused'
        fn = f'{n:04d}_{tag}.wav'
        rec = rom.d[rom.samples_at + n * 22:rom.samples_at + (n + 1) * 22]
        fine = (int.from_bytes(rec[4:6], 'big') - 1024) / 10
        e.update(fineCents=fine, loopFineCents=(int.from_bytes(rec[14:16], 'big') - 1024) / 10)
        wav24(os.path.join(a.out, 'samples', fn), x, a.rate, s['root'], (lp - first, end - first), fine)
        e.update(file=fn, frames=len(x), startFrame=start - first, loopFrame=lp - first, peakDb=round(20 * np.log10(max(1, np.abs(x).max()) / 131072), 2))
        index.append(e)
        frames += len(x)

    json.dump({'rate': a.rate, 'sampleCount': rom.sample_count, 'frames': frames, 'samples': index},
              open(os.path.join(a.out, 'index.json'), 'w'), indent=1)
    json.dump(mss, open(os.path.join(a.out, 'multisamples.json'), 'w'), indent=1)
    written = sum(1 for e in index if 'file' in e)
    print(f'{written}/{rom.sample_count} samples, {frames} frames ({frames / a.rate / 60:.1f} min at {a.rate} Hz), '
          f'{len(mss)} multisamples, unused samples {sum(1 for e in index if not e["usedBy"])}')


if __name__ == '__main__':
    main()
