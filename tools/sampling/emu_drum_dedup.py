#!/usr/bin/env python3
"""Which drum kit keys play the very same sound: every key of every kit rendered by the
88EmuCli SC-8850 emulation (deterministic, so identical settings give bit-identical output at
the same point of the render), then grouped. Only the first key of each group needs recording.

    local/venv/bin/python tools/sampling/emu_drum_dedup.py --cli .../88EmuCli --roms .../roms \
        --definition local/instruments/SC-8850.domino.xml --map 8850Map -o local/sampling_plans/drum_groups.json
"""
import argparse
import hashlib
import json
import os
import re
import struct
import subprocess
import tempfile
import xml.etree.ElementTree as ET

import numpy as np
from scipy.io import wavfile

SLOT = 2.6        # seconds per key: 2.4 s of sound, then All Sound Off
START = 1.0


def vlq(n):
    o = [n & 0x7F]
    n >>= 7
    while n:
        o.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(o)


def gs(addr, data):
    body = [0x41, 0x10, 0x42, 0x12] + list(addr) + list(data)
    s = sum(list(addr) + list(data))
    body += [(128 - s % 128) % 128, 0xF7]
    return bytes([0xF0]) + vlq(len(body)) + bytes(body)


def write_midi(path, msb, lsb, pc, velocity):
    ev = [(0.2, gs([0x40, 1, a], [0])) for a in (0x33, 0x3A, 0x58)]      # effects off: exact silence
    ev += [(0.3, bytes([0xB9, 0, msb])), (0.3, bytes([0xB9, 32, lsb])), (0.3, bytes([0xC9, pc]))]
    ev += [(0.3, bytes([0xB9, cc, 0])) for cc in (91, 93, 94)]
    for k in range(128):
        t = START + k * SLOT
        ev += [(t, bytes([0x99, k, velocity])), (t + 0.2, bytes([0x89, k, 0])), (t + SLOT - 0.2, bytes([0xB9, 120, 0]))]
    ev.sort(key=lambda e: e[0])
    body, last = b'', 0
    for t, d in ev:
        tk = int(t * 960)
        body += vlq(tk - last) + d
        last = tk
    body += b'\x00\xff\x2f\x00'
    open(path, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480) + b'MTrk' + struct.pack('>I', len(body)) + body)


def kits_of(definition, mapname):
    raw = open(definition, 'rb').read()
    m = re.search(rb'encoding="([^"]+)"', raw[:200])
    text = re.sub(r'<\?xml[^>]*\?>', '', raw.decode(m.group(1).decode() if m else 'utf-8', 'replace'), count=1)
    root = ET.fromstring(text)
    mp = [x for x in root.find('DrumSetList').findall('Map') if x.get('Name') == mapname][0]
    return [(int(pc.get('PC')) - 1, int(b.get('MSB')), int(b.get('LSB')), b.get('Name'))
            for pc in mp.findall('PC') for b in pc.findall('Bank')]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cli', required=True)
    ap.add_argument('--roms', required=True)
    ap.add_argument('--definition', required=True)
    ap.add_argument('--map', default='8850Map')
    ap.add_argument('--velocity', type=int, default=127)
    ap.add_argument('-o', '--output', required=True)
    a = ap.parse_args()
    tmp = tempfile.mkdtemp()
    kits = kits_of(a.definition, a.map)
    groups = {}      # (key, digest) -> first (kit, key)
    table = []
    for pc, msb, lsb, name in kits:
        mid, wav = os.path.join(tmp, 'k.mid'), os.path.join(tmp, 'k.wav')
        write_midi(mid, msb, lsb, pc, a.velocity)
        subprocess.run([a.cli, '--rom-dir', a.roms, '--device', 'sc8850', '--reset', 'gs', '--sample-rate', '32000',
                        '--bits', '24', '--limiter', 'off', '--overwrite', '--quiet', '--tail-ms', '500',
                        '--output', wav, mid], check=True, capture_output=True)
        sr, x = wavfile.read(wav)
        entry = {'name': name, 'program': pc, 'msb': msb, 'lsb': lsb, 'keys': []}
        new = 0
        for k in range(128):
            seg = x[int((START + k * SLOT) * sr):int((START + (k + 1) * SLOT - 0.25) * sr)]
            if not np.any(seg):
                continue
            digest = hashlib.sha1(seg.tobytes()).hexdigest()
            first = groups.setdefault((k, digest), (name, pc, k))
            if first == (name, pc, k):
                new += 1
            entry['keys'].append({'key': k, 'peakDb': round(20 * np.log10(np.abs(seg).max() / 2 ** 31), 1),
                                  'sameAs': None if first == (name, pc, k) else {'kit': first[0], 'program': first[1], 'key': first[2]}})
        table.append(entry)
        print(f'{name:14s} PC{pc + 1:3d}: {len(entry["keys"])} keys sound, {new} new', flush=True)
    uniq = sum(1 for e in table for k in e['keys'] if k['sameAs'] is None)
    total = sum(len(e['keys']) for e in table)
    print(f'{total} sounding keys, {uniq} distinct sounds')
    json.dump(table, open(a.output, 'w'), indent=1)


if __name__ == '__main__':
    main()
