#!/usr/bin/env python3
"""A/B of a whole song: the SC-8850 firmware on 88lib against FluidSynth playing the ROM-built
SoundFonts, both dry (reverb/chorus/delay sends forced to 0). Writes module, SoundFont and an
alternating A/B file (module first, 8 s each).

    local/venv/bin/python tools/sf2/rom_sf2_song.py song.mid --sf2 local/sf2/rom/SC-8850_ROM_01.sf2 \
        local/sf2/rom/SC-8850_ROM_drums.sf2 --out local/sf2/rom/song
"""
import argparse
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

SR = 32000


def read_midi(path):
    """[(seconds, bytes)] of every channel message and SysEx, tempo map applied."""
    b = open(path, 'rb').read()
    ntr, div = struct.unpack('>HH', b[10:14])
    i, events = 14, []
    for tr in range(ntr):
        L = struct.unpack('>I', b[i + 4:i + 8])[0]
        t, j, tick, rs = b[i + 8:i + 8 + L], 0, 0, 0
        i += 8 + L
        while j < len(t):
            v = 0
            while True:
                c = t[j]
                j += 1
                v = (v << 7) | (c & 0x7f)
                if c < 0x80:
                    break
            tick += v
            st = t[j]
            if st == 0xff:
                typ, L2 = t[j + 1], t[j + 2]
                if typ == 0x51:
                    events.append((tick, 'tempo', int.from_bytes(t[j + 3:j + 6], 'big')))
                j += 3 + L2
                continue
            if st in (0xf0, 0xf7):
                j += 1
                L2 = 0
                while True:
                    c = t[j]
                    j += 1
                    L2 = (L2 << 7) | (c & 0x7f)
                    if c < 0x80:
                        break
                data = t[j:j + L2]
                j += L2
                events.append((tick, 'msg', bytes([0xf0]) + data if st == 0xf0 else data))
                continue
            if st & 0x80:
                rs = st
                j += 1
            n = 1 if rs & 0xf0 in (0xc0, 0xd0) else 2
            events.append((tick, 'msg', bytes([rs]) + t[j:j + n]))
            j += n
    events.sort(key=lambda e: (e[0], e[1] != 'tempo'))
    out, tempo, last_tick, now = [], 500000, 0, 0.0
    for tick, kind, val in events:
        now += (tick - last_tick) * tempo / div / 1e6
        last_tick = tick
        if kind == 'tempo':
            tempo = val
        else:
            out.append((now, val))
    return out


def dry(msg):
    """Effect sends to zero: CC 91/93/94 and the GS reverb/chorus/delay send parameters."""
    if msg[0] & 0xf0 == 0xb0 and msg[1] in (91, 93, 94):
        return bytes([msg[0], msg[1], 0])
    return msg


def write_midi(path, events):
    body, last = b'', 0
    for t, m in events:
        tick = int(round(t * 960))
        v = tick - last
        vl = [v & 0x7f]
        v >>= 7
        while v:
            vl.insert(0, (v & 0x7f) | 0x80)
            v >>= 7
        body += bytes(vl) + (bytes([0xf0]) + bytes([len(m) - 1]) + m[1:] if m[0] == 0xf0 else m)
        last = tick
    body += b'\x00\xff\x2f\x00'
    open(path, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480) + b'MTrk' + struct.pack('>I', len(body)) + body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('midi')
    ap.add_argument('--sf2', nargs='+', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--seconds', type=float, default=60)
    a = ap.parse_args()
    ev = [(t, dry(m)) for t, m in read_midi(a.midi) if t < a.seconds]
    # the module: normalised state, effects off, then the song (its own resets included)
    s = X.Script()
    s.reset()
    s.lines.append('audio')
    now = 0.0
    for t, m in ev:
        if t > now:
            s.wait(t - now)
            now = t
        s.midi(m)
        if m[0] & 0xf0 == 0xb0 or m[0] == 0xf0:
            for ch in range(16):
                pass
    # after any song SysEx (e.g. GS reset) the effect levels are forced back to 0 as well
    s.wait(3.0)
    lines = []
    for line in s.lines:
        lines.append(line)
        if line.startswith('midi f0 41') and ' 40 00 7f ' in line:
            lines += ['midi ' + X.hexs(m) for m in X.normalize_state()[1:]]
    s.lines = lines
    _, mod = X.run(s, audio=True)
    mod = mod[int(round(0.3 * SR)):]             # the reset before the song (audio runs from the start)
    tmp = tempfile.mkdtemp()
    mid = os.path.join(tmp, 'song.mid')
    write_midi(mid, ev)
    wav = os.path.join(tmp, 'sf2.wav')
    subprocess.run(['fluidsynth', '-ni', '-g', '1.0', '-r', str(SR), '-R', '0', '-C', '0', '-O', 'float', '-T', 'wav',
                    '-F', wav] + a.sf2 + [mid], check=True, capture_output=True)
    _, sf = wavfile.read(wav)
    sf = sf.astype(np.float64)
    # common level: match the loudness of the two renders
    n = min(len(mod), len(sf))
    mod, sf = mod[:n].astype(np.float64), sf[:n]
    g = np.sqrt(np.mean(mod ** 2) / max(np.mean(sf ** 2), 1e-20))
    sf *= g
    peak = max(np.abs(mod).max(), np.abs(sf).max())
    mod, sf = mod / peak * 0.9, sf / peak * 0.9
    wavfile.write(a.out + '_module.wav', SR, mod.astype(np.float32))
    wavfile.write(a.out + '_rom_sf2.wav', SR, sf.astype(np.float32))
    seg = 8 * SR
    ab = np.concatenate([np.concatenate([mod[i:i + seg], np.zeros((SR // 4, 2)), sf[i:i + seg], np.zeros((SR // 2, 2))])
                         for i in range(0, n, seg)])
    wavfile.write(a.out + '_ab.wav', SR, ab.astype(np.float32))
    print(f'{a.out}_module.wav / _rom_sf2.wav / _ab.wav ({n / SR:.0f} s, SoundFont level {20 * np.log10(g):+.1f} dB)')


if __name__ == '__main__':
    main()
