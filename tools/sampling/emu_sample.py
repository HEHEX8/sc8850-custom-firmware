#!/usr/bin/env python3
"""Records a planned sampling plan (tools/sampling/make_plan.py) on the 88EmuCli SC-8850 emulation instead
of the module, into the same layout `I2SCapture --sample-tones` writes (one WAV per note and a
tone.json per tone), so the SoundFont pipeline can be run and checked without the hardware.
The emulation's envelopes run faster than the module's: use it to test, record the module for keeps.

    local/venv/bin/python tools/sampling/emu_sample.py --cli .../88EmuCli --roms .../roms \
        local/samples/plan_8850.json local/samples/emu [--only '8850Map/000-*'] [--jobs 8]
"""
import argparse
import fnmatch
import json
import os
import struct
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import sys

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from emu_probe import normalize_state, smf_event as smf, roland  # noqa: E402

SR = 32000
LEAD = 1.0          # first note (the render settles the song reset before it)
OFFSET = 0.2012     # the render's output lags the MIDI by this much (measured with claves)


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


def write_wav(path, x):
    """24-bit stereo, the layout the recorder writes (WAVE_FORMAT_EXTENSIBLE not needed to read back)."""
    v = np.clip(np.round(x * 2 ** 23), -2 ** 23, 2 ** 23 - 1).astype(np.int32)
    b = np.zeros((v.size, 3), np.uint8)
    f = v.reshape(-1)
    b[:, 0], b[:, 1], b[:, 2] = f & 0xFF, (f >> 8) & 0xFF, (f >> 16) & 0xFF
    data = b.tobytes()
    fmt = struct.pack('<HHIIHH', 1, 2, SR, SR * 6, 6, 24)
    with open(path + '.tmp', 'wb') as h:
        h.write(b'RIFF' + struct.pack('<I', 4 + 8 + len(fmt) + 8 + len(data)) + b'WAVE')
        h.write(b'fmt ' + struct.pack('<I', len(fmt)) + fmt + b'data' + struct.pack('<I', len(data)) + data)
    os.replace(path + '.tmp', path)


def render(tone, notes, slot, cli, roms, tmp):
    """notes: [(key, velocity)], each in its own slot. Returns the stereo float render and slot starts."""
    ch = 9 if tone['drum'] else 0
    # the hardware sampler's state: GS Reset, 0.1 s for it to settle, the rest
    ev = [(0.05 if i == 0 else 0.15 + 0.001 * i, smf(m)) for i, m in enumerate(normalize_state())]
    ev += [(0.45, bytes([0xB0 | ch, 0, tone['msb']])), (0.45, bytes([0xB0 | ch, 32, tone['lsb']])),
           (0.45, bytes([0xC0 | ch, tone['program']]))]
    ev += [(0.45, bytes([0xB0 | ch, cc, v])) for cc, v in ((7, 127), (11, 127), (10, 64), (91, 0), (93, 0), (94, 0))]
    starts = []
    for i, (key, vel) in enumerate(notes):
        t = LEAD + i * slot
        ev += [(t, bytes([0x90 | ch, key, vel])), (t + tone['hold'], bytes([0x80 | ch, key, 0])),
               (t + slot - 0.05, bytes([0xB0 | ch, 120, 0]))]
        starts.append(t)
    ev.sort(key=lambda e: e[0])
    body, last = b'', 0
    for t, d in ev:
        tk = int(t * 960)
        body += vlq(tk - last) + d
        last = tk
    body += b'\x00\xff\x2f\x00'
    base = os.path.join(tmp, tone['id'].replace('/', '_'))
    open(base + '.mid', 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480) + b'MTrk' + struct.pack('>I', len(body)) + body)
    subprocess.run([cli, '--rom-dir', roms, '--device', 'sc8850', '--reset', 'gs', '--sample-rate', str(SR), '--bits', '24',
                    '--limiter', 'off', '--overwrite', '--quiet', '--tail-ms', '300', '--output', base + '.wav', base + '.mid'],
                   check=True, capture_output=True)
    sr, x = wavfile.read(base + '.wav')
    os.remove(base + '.wav')
    return x.astype(np.float64) / 2 ** 31, starts


def take(x, t, slot):
    """One note's slot, cut after its last non-silent sample (the effects are off: silence is 0)."""
    seg = x[int((t + OFFSET - 0.01) * SR):int((t + OFFSET + slot - 0.1) * SR)]
    nz = np.nonzero(np.abs(seg).max(axis=1) > 0)[0]
    return seg[:nz[-1] + 1] if len(nz) else seg[:1]


def sample_tone(tone, out, cli, roms, tmp):
    d = os.path.join(out, tone['id'])
    if os.path.exists(os.path.join(d, 'tone.json')):
        return f"{tone['id']}: done before"
    os.makedirs(d, exist_ok=True)
    slot = tone['hold'] + tone['release'] + 0.3
    info = {k: tone[k] for k in ('id', 'name', 'msb', 'lsb', 'program', 'drum', 'hold')}
    info |= {'sampleRate': SR, 'bits': 24, 'volume': 127, 'source': 'emulator'}
    if not tone['drum']:
        notes = [(z['root'], l['velocity']) for l in tone['layers'] for z in tone['zones']]
        x, starts = render(tone, notes, slot, cli, roms, tmp)
        files = {}
        for (key, vel), t in zip(notes, starts):
            name = f'k{key:03d}_v{vel:03d}.wav'
            seg = take(x, t, slot)
            write_wav(os.path.join(d, name), seg)
            files[(key, vel)] = {'file': name, 'peakDb': round(20 * np.log10(np.abs(seg).max() + 1e-12), 1),
                                 'tailCut': False, 'clipped': bool(np.abs(seg).max() >= 1)}
        info['velocity'] = tone['velocity']
        info['layers'] = [{'lo': l['lo'], 'hi': l['hi'], 'velocity': l['velocity'], **({'filter': l['filter']} if 'filter' in l else {}),
                           'zones': [files[(z['root'], l['velocity'])] | z for z in tone['zones']]} for l in tone['layers']]
    else:
        keys = [k for k in tone['drumKeys'] if 'layers' in k]
        notes = [(k['key'], l['velocity']) for k in keys for l in k['layers']]
        x, starts = render(tone, notes, slot, cli, roms, tmp) if notes else (None, [])
        files = {}
        for (key, vel), t in zip(notes, starts):
            name = f'k{key:03d}_v{vel:03d}.wav'
            seg = take(x, t, slot)
            write_wav(os.path.join(d, name), seg)
            files[(key, vel)] = {'file': name, 'peakDb': round(20 * np.log10(np.abs(seg).max() + 1e-12), 1)}
        info['keys'] = []
        for k in tone['drumKeys']:
            if 'sameAs' in k:
                info['keys'].append({'key': k['key'], 'sameAs': k['sameAs']})
            else:
                info['keys'].append({'key': k['key'], 'sweep': k['velocity']['sweep'], 'starts': k['velocity']['starts'],
                                     'determined': True,
                                     'notes': [files[(k['key'], l['velocity'])] | {'velocity': l['velocity'], 'lo': l['lo'], 'hi': l['hi'],
                                               **({'filter': l['filter']} if 'filter' in l else {})} for l in k['layers']]})
    json.dump(info, open(os.path.join(d, 'tone.json'), 'w'), indent=1)
    return f"{tone['id']} {tone['name']}: {len(notes)} notes"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cli', required=True)
    ap.add_argument('--roms', required=True)
    ap.add_argument('plan')
    ap.add_argument('out')
    ap.add_argument('--only', action='append')
    ap.add_argument('--jobs', type=int, default=8)
    a = ap.parse_args()
    tones = [t for t in json.load(open(a.plan))['tones'] if t.get('mode') == 'planned']
    if a.only:
        tones = [t for t in tones if any(fnmatch.fnmatch(t['id'], p) for p in a.only)]
    tmp = tempfile.mkdtemp()
    with ThreadPoolExecutor(a.jobs) as ex:
        for msg in ex.map(lambda t: sample_tone(t, a.out, a.cli, a.roms, tmp), tones):
            print(msg, flush=True)


if __name__ == '__main__':
    main()
