#!/usr/bin/env python3
"""Hardware: how a system effect's tail ends (decays to digital silence, or settles into a residual). Records the module's
digital output (ffmpeg, avfoundation device "SC-8850 Capture", 32 kHz 24-bit) while sending a setup and a 1.5 s piano chord
over USB Part A (the shared stimulus tools/common/sc8850_stimulus.py, the emulator tools send the same), and stops as soon as the output has been exactly 0 for SILENT seconds after the release (or at MAX).
Writes a 24-bit WAV and prints rms / nonzero / DC per 10 s.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_tail.py OUT.wav --delay-macro 2 --delay-fb 127 [--max 300] [--silent 5]
    local/venv/bin/python tools/hwtest/sc8850_hwtest_tail.py OUT.wav --chorus-macro 6 --chorus-fb 127
    local/venv/bin/python tools/hwtest/sc8850_hwtest_tail.py OUT.wav --efx-type 0122 --max 40 [--efx-param 4=0 ...]
"""
import argparse
import os
import struct
import subprocess
import sys
import threading
import time

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402
import sc8850_stimulus as S  # noqa: E402

SR = 32000


def setup(a):
    """the shared stimulus (tools/common/sc8850_stimulus.py), the same one the emulator tools send"""
    params = [tuple(int(x) for x in pv.split('=')) for pv in a.efx_param or []]
    return S.efx_tail(efx_type=int(a.efx_type, 16) if a.efx_type is not None else None, efx_params=params, seed=a.seed,
                      sys0=a.sys0, delay=(a.delay_macro, a.delay_fb) if a.delay_macro is not None else None,
                      chorus=(a.chorus_macro, a.chorus_fb) if a.chorus_macro is not None else None)


def write_wav(path, frames):
    data = frames.astype('<i4')
    b = np.stack([(data >> s) & 0xff for s in (0, 8, 16)], axis=-1).astype(np.uint8).tobytes()
    fmt = struct.pack('<HHIIHH', 1, 2, SR, SR * 6, 6, 24)
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(b)) + b'WAVE' + b'fmt ' + struct.pack('<I', 16) + fmt + b'data' + struct.pack('<I', len(b)) + b)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--efx-type', help='insertion effect type, hex MSB LSB (e.g. 0122)')
    ap.add_argument('--efx-param', action='append', help='n=v: EFX parameter n set to v (repeatable)')
    ap.add_argument('--delay-macro', type=int)
    ap.add_argument('--delay-fb', type=int)
    ap.add_argument('--chorus-macro', type=int)
    ap.add_argument('--chorus-fb', type=int)
    ap.add_argument('--seed', type=int, default=0, help='stimulus variant 0-11 (sc8850_stimulus.SEEDS)')
    ap.add_argument('--sys0', action='store_true', help='reverb / chorus / delay levels 0')
    ap.add_argument('--max', type=float, default=300)
    ap.add_argument('--silent', type=float, default=5)
    a = ap.parse_args()
    ff = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'avfoundation', '-i', ':SC-8850 Capture',
                           '-ar', str(SR), '-ac', '2', '-f', 's24le', 'pipe:1'], stdout=subprocess.PIPE)
    chunks, released = [], [None]

    def play():
        time.sleep(0.5)
        subprocess.run([H.SYSEXIO, H.PORT] + setup(a) + ['listen:0.1'], capture_output=True)
        released[0] = sum(len(c) for c in chunks) // 6        # frames recorded when the release went out
    threading.Thread(target=play, daemon=True).start()
    zeros, total, stop = 0, 0, 'max'
    while total < a.max * SR:
        b = ff.stdout.read(6 * 3200)
        if not b:
            stop = 'ffmpeg ended'
            break
        chunks.append(b)
        v = np.frombuffer(b, np.uint8).reshape(-1, 3).astype(np.int32)
        v = v[:, 0] | (v[:, 1] << 8) | (v[:, 2] << 16)
        v = np.where(v >= 1 << 23, v - (1 << 24), v)
        total += len(v) // 2
        if released[0] is not None:
            nz = np.nonzero(v)[0]
            zeros = zeros + len(v) // 2 if len(nz) == 0 else (len(v) - 1 - nz[-1]) // 2
            if zeros >= a.silent * SR:
                stop = 'silent'
                break
    ff.terminate()
    raw = np.frombuffer(b''.join(chunks), np.uint8)
    raw = raw[:len(raw) // 6 * 6].reshape(-1, 3).astype(np.int32)
    v = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
    v = np.where(v >= 1 << 23, v - (1 << 24), v).reshape(-1, 2)
    write_wav(a.out, v)
    rel = (released[0] or 0) / SR
    nz = np.nonzero(np.any(v != 0, axis=1))[0]
    last = nz[-1] / SR - rel if len(nz) else None
    peak = int(np.abs(v).max()) if len(v) else 0
    if peak < 10000:            # the chord never sounded: the module did not take the setup (round 90: it stalled)
        stop = 'INVALID (no sound, peak %d)' % peak
    print(f'{a.out}: stopped by {stop} at {len(v) / SR - rel:.1f} s after the release; last nonzero '
          + (f'{last:.2f} s after the release' if last is not None else 'none'))
    r0 = int(rel * SR)
    for t in range(0, int((len(v) - r0) / SR), 10):
        seg = v[r0 + t * SR:r0 + (t + 10) * SR].astype(float)
        if len(seg):
            print(f'  {t:4d} s: rms {np.sqrt((seg ** 2).mean()):10.1f}  nonzero {(seg != 0).mean():.2f}  dc {seg.mean():+.1f}')


if __name__ == '__main__':
    main()
