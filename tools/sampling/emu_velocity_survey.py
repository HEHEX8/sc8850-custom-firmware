#!/usr/bin/env python3
"""How each tone's (or drum key's) timbre moves with velocity, measured on the 88EmuCli SC-8850 emulation
(its attacks match the module closely): short notes at one key over a range of velocities,
1/3-octave band shapes compared with the loudest. Tones whose shape moves only within a
sample layer (the ROM gives the layers) are candidates for a velocity-to-filter modulator
instead of extra recorded layers.

    local/venv/bin/python tools/sampling/emu_velocity_survey.py --cli ... --roms ... \
        --tones local/rom/8850map.json -o local/sampling_plans/velocity_8850.json [--jobs 6]

--tones: a list of {program, msb, lsb[, channel, key]}; drums use channel 9 and the key.
"""
import argparse
import json
import os
import struct
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from scipy.io import wavfile

VELS = [127, 112, 96, 80, 64, 48, 32, 16]
SLOT, NOTE = 0.6, 0.3
KEY = 60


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


def bands(seg, sr):
    m = seg.astype(np.float64)
    n = 1 << 13
    w = np.hanning(min(len(m), n))[:, None]
    p = (np.abs(np.fft.rfft(m[:n] * w, n, axis=0)) ** 2).sum(axis=1)
    f = np.fft.rfftfreq(n, 1 / sr)
    out = []
    for b in range(24):
        c = 63 * 2 ** (b / 3)
        sel = (f >= c * 2 ** (-1 / 6)) & (f < c * 2 ** (1 / 6))
        out.append(10 * np.log10(p[sel].sum() + 1e-20))
    return np.array(out)


def shape(a, b):
    ok = (a > a.max() - 50) | (b > b.max() - 50)
    d = (a - b)[ok]
    return float(np.sqrt(((d - d.mean()) ** 2).mean()))


def survey(batch, cli, roms, tmp):
    mid, wav = os.path.join(tmp, f'{batch[0]["i"]}.mid'), os.path.join(tmp, f'{batch[0]["i"]}.wav')
    ev = [(0.2, gs([0x40, 1, a], [0])) for a in (0x33, 0x3A, 0x58)]
    t = 0.5
    slots = []
    for tone in batch:
        ch, key = tone.get('channel', 0), tone.get('key', KEY)
        ev += [(t, bytes([0xB0 | ch, 0, tone['msb']])), (t, bytes([0xB0 | ch, 32, tone['lsb']])), (t, bytes([0xC0 | ch, tone['program']])),
               (t, bytes([0xB0 | ch, 91, 0])), (t, bytes([0xB0 | ch, 93, 0])), (t, bytes([0xB0 | ch, 94, 0])), (t, bytes([0xB0 | ch, 7, 127]))]
        t += 0.3
        for v in VELS:
            ev += [(t, bytes([0x90 | ch, key, v])), (t + NOTE, bytes([0x80 | ch, key, 0])), (t + NOTE, bytes([0xB0 | ch, 120, 0]))]
            slots.append((tone['i'], v, t))
            t += SLOT
    ev.sort(key=lambda e: e[0])
    body, last = b'', 0
    for tt, d in ev:
        tk = int(tt * 960)
        body += vlq(tk - last) + d
        last = tk
    body += b'\x00\xff\x2f\x00'
    open(mid, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480) + b'MTrk' + struct.pack('>I', len(body)) + body)
    subprocess.run([cli, '--rom-dir', roms, '--device', 'sc8850', '--reset', 'gs', '--sample-rate', '32000', '--bits', '24',
                    '--limiter', 'off', '--overwrite', '--quiet', '--tail-ms', '500', '--output', wav, mid],
                   check=True, capture_output=True)
    sr, x = wavfile.read(wav)
    x = x.astype(np.float64) / 2 ** 31
    res = {}
    for i, v, tt in slots:
        seg = x[int(tt * sr):int((tt + NOTE) * sr)]
        pk = np.abs(seg).max(axis=1)
        if pk.max() <= 0:
            res.setdefault(i, {})[v] = None
            continue
        on = int(np.argmax(pk > pk.max() * 1e-2))
        seg = seg[on:on + int(0.26 * sr)]
        res.setdefault(i, {})[v] = (bands(seg, sr), 10 * np.log10((seg ** 2).mean() + 1e-20))
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--cli', required=True)
    ap.add_argument('--roms', required=True)
    ap.add_argument('--tones', required=True)
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('--jobs', type=int, default=6)
    ap.add_argument('--batch', type=int, default=40)
    a = ap.parse_args()
    tones = json.load(open(a.tones))
    for i, t in enumerate(tones):
        t['i'] = i
    tmp = tempfile.mkdtemp()
    batches = [tones[i:i + a.batch] for i in range(0, len(tones), a.batch)]
    results = {}
    with ThreadPoolExecutor(a.jobs) as ex:
        for r in ex.map(lambda b: survey(b, a.cli, a.roms, tmp), batches):
            results.update(r)
    out = []
    for t in tones:
        r = results.get(t['i'], {})
        top = r.get(127)
        row = {k: t[k] for k in ('program', 'msb', 'lsb', 'name', 'velocitySplits', 'channel', 'key', 'kit') if k in t}
        if top:
            row['shape'] = {v: round(shape(top[0], r[v][0]), 2) for v in VELS[1:] if r.get(v)}
            row['levelDb'] = {v: round(r[v][1] - top[1], 2) for v in VELS[1:] if r.get(v)}
            row['bands'] = {v: [round(float(x), 2) for x in r[v][0]] for v in VELS if r.get(v)}
        out.append(row)
    json.dump(out, open(a.output, 'w'), indent=1)
    print(f'{len(out)} tones surveyed')


if __name__ == '__main__':
    main()
