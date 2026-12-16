#!/usr/bin/env python3
"""Plays a Standard MIDI File (format 0/1) through the instrumented SC-8850 emulator (local xptrace)
and writes the output as a 32 kHz stereo WAV (16 bit), or with OUT.npy the raw float32 output.

    local/venv/bin/python tools/common/smf_to_xptrace.py SONG.mid OUT.wav [--tail 3] [--patch LINES.txt]

--patch: 'progpatch' / 'rompatch' lines (e.g. tools/custom/sc8850_bugfix.py output) applied to the ROMs before boot.
"""
import argparse
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402


def vlq(b, p):
    v = 0
    while True:
        c = b[p]
        p += 1
        v = (v << 7) | (c & 0x7f)
        if not c & 0x80:
            return v, p


def events(path):
    """[(tick, bytes, port)] of channel and SysEx messages, merged over tracks (port from the track's SMF MIDI Port
    meta event FF 21, 0 if none), plus [(tick, tempo us)], division."""
    d = open(path, 'rb').read()
    _, ntr, div = struct.unpack('>HHH', d[8:14])
    p, evs, tempos = 14, [], []
    for _ in range(ntr):
        n = struct.unpack('>I', d[p + 4:p + 8])[0]
        b, q, t, rs, port = d[p + 8:p + 8 + n], 0, 0, 0, 0
        p += 8 + n
        while q < len(b):
            dt, q = vlq(b, q)
            t += dt
            s = b[q]
            if s == 0xff:
                typ, n2 = b[q + 1], None
                n2, q2 = vlq(b, q + 2)
                if typ == 0x51:
                    tempos.append((t, int.from_bytes(b[q2:q2 + 3], 'big')))
                elif typ == 0x21 and n2 == 1:
                    port = b[q2]
                q = q2 + n2
                if typ == 0x2f:
                    break
            elif s in (0xf0, 0xf7):
                n2, q2 = vlq(b, q + 1)
                evs.append((t, (b'\xf0' if s == 0xf0 else b'') + b[q2:q2 + n2], port))
                q = q2 + n2
            else:
                if s & 0x80:
                    rs, q = s, q + 1
                ln = 1 if rs & 0xf0 in (0xc0, 0xd0) else 2
                evs.append((t, bytes([rs]) + b[q:q + ln], port))
                q += ln
    evs.sort(key=lambda e: e[0])
    return evs, sorted(tempos) or [(0, 500000)], div


def script(path, tail=3.0):
    evs, tempos, div = events(path)
    s = X.Script()
    s.lines.append('writes 0')     # the module as powered on: the song sets itself up
    s.wait(0.1)
    sec, last_tick, ti, tempo, last_sec = 0.0, 0, 0, tempos[0][1], 0.0
    ported = any(port for _, _, port in evs)     # an SMF that names ports: each goes to its USB port (Part A-D)
    for t, m, port in evs:
        while ti < len(tempos) and tempos[ti][0] <= t:
            sec += (tempos[ti][0] - last_tick) * tempo / div / 1e6
            last_tick, tempo = tempos[ti][0], tempos[ti][1]
            ti += 1
        sec += (t - last_tick) * tempo / div / 1e6
        last_tick = t
        if sec > last_sec:
            s.wait(sec - last_sec)
            last_sec = sec
        if ported:
            s.lines.append(f'midip {port} ' + ' '.join(f'{x:02x}' for x in m))
        else:
            s.midi(m)
    s.wait(tail)
    return s


def render(path, out, tail=3.0, patch=None):
    s = script(path, tail)
    if patch:
        s.lines = [l for l in open(patch).read().splitlines() if l.strip()] + s.lines
    tmp = tempfile.mkdtemp()
    raw = os.path.join(tmp, 'a.raw')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), raw], input='\n'.join(s.lines) + '\n',
                   text=True, check=True, capture_output=True)
    a = np.fromfile(raw, np.float32).reshape(-1, 2)
    if out.endswith('.npy'):     # 第 117 回: .npy なら生の出力 (float32、丸めなし) をそのまま書く (実機との細かい比べ用)
        np.save(out, a)
        return len(a) / 32000, float(np.abs(a).max())
    v = (np.clip(a, -1, 1) * 32767).astype('<i2')
    with open(out, 'wb') as f:
        data = v.tobytes()
        f.write(b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVE' +
                struct.pack('<4sIHHIIHH', b'fmt ', 16, 1, 2, 32000, 128000, 4, 16) + b'data' + struct.pack('<I', len(data)) + data)
    return len(a) / 32000, float(np.abs(a).max())


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('smf')
    ap.add_argument('out')
    ap.add_argument('--tail', type=float, default=3.0)
    ap.add_argument('--patch')
    a = ap.parse_args()
    dur, peak = render(a.smf, a.out, a.tail, a.patch)
    print(f'{a.out}: {dur:.1f} s, peak {20 * np.log10(max(peak, 1e-9)):.1f} dBFS')
