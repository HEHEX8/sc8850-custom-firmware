#!/usr/bin/env python3
"""Black-box probing of the SC-8850 firmware on the 88EmuCli emulation: each test resets the
module (GS reset, effects off), sets up a part, sends the message under test and plays a
reference note; its output is compared with the same slot without the message. The emulation
is deterministic, so any difference means the firmware acted on the message.

Library module; see tools/firmware/sc8850_midi_probe.py for the probes themselves.
"""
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

import paths

SR = 32000
SLOT = 1.5          # seconds per test (1440 MIDI ticks = 48000 samples: every slot on the same grid)
OFFSET = 0.2012     # the render lags the MIDI by this much
CLI = paths.EMU_CLI
ROMS = paths.ROMS


def vlq(n):
    o = [n & 0x7F]
    n >>= 7
    while n:
        o.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(o)


def roland(model, addr, data, cmd=0x12, dev=0x10):
    """A Roland DT1 (or RQ1 with cmd 0x11) as raw bytes, F0 .. F7."""
    s = sum(list(addr) + list(data))
    return bytes([0xF0, 0x41, dev]) + (bytes(model) if isinstance(model, (list, tuple, bytes)) else bytes([model])) + \
        bytes([cmd]) + bytes(addr) + bytes(data) + bytes([(128 - s % 128) % 128, 0xF7])


def gs(addr, data):
    return roland(0x42, addr, data)


def smf_event(msg):
    """Raw MIDI message -> SMF event body (SysEx gets its length prefix)."""
    if msg[0] == 0xF0:
        return bytes([0xF0]) + vlq(len(msg) - 1) + msg[1:]
    return msg


def normalize_state():
    """The module in a known state, the same on the emulation and on the hardware (the Swift
    sampler sends the same, ToneSamplerRun.calibrate): GS Reset; what GS Reset leaves alone set
    explicitly (0C 10 00 system master tune to centre, and for all 16 parts 40 4x 19 part switch
    on and 40 4x 30-37 panel tone modify centred, although GS Reset resets those on the emulation);
    reverb, chorus and delay levels 0 (dry output, digital silence)."""
    msgs = [gs([0x40, 0, 0x7F], [0]), gs([0x0C, 0x10, 0x00], [0x00, 0x04, 0x00, 0x00])]
    for x in range(16):
        msgs.append(gs([0x40, 0x40 | x, 0x19], [0x01]))
        msgs += [gs([0x40, 0x40 | x, 0x30 + i], [0x40]) for i in range(8)]
    msgs += [gs([0x40, 1, a], [0]) for a in (0x33, 0x3A, 0x58)]
    return msgs


def base_setup(ch, msb=0, lsb=4, pc=0):
    return normalize_state() + \
        [bytes([0xB0 | ch, 0, msb]), bytes([0xB0 | ch, 32, lsb]), bytes([0xC0 | ch, pc])] + \
        [bytes([0xB0 | ch, cc, v]) for cc, v in ((91, 0), (93, 0), (94, 0))]


def render(tests, tmp):
    """tests: list of dicts {setup: [msgs], pre: [msgs] (the message under test), basePre: [msgs]
    (sent in the baseline slot instead), ch, key, vel, hold, during: [(dt, msg)]}. Two slots each: without and with `pre`. Returns [(base, probe)] audio."""
    ev = []
    t = 1.0
    slots = []
    for test in tests:
        for with_msg in (False, True):
            ev += [(t, m) for m in test.get('setup', [])]
            # 0.2 s for the reset to settle, then the message, then the note
            if with_msg:
                ev += [(t + 0.25, m) for m in test.get('pre', [])]
            else:
                ev += [(t + 0.25, m) for m in test.get('basePre', [])]      # what the baseline shares with the probe
            on = t + 0.35
            ch, key = test['ch'], test['key']
            ev.append((on, bytes([0x90 | ch, key, test.get('vel', 100)])))
            for dt, m in test.get('during', []):
                if with_msg:
                    ev.append((on + dt, m))
            ev.append((on + test.get('hold', 0.6), bytes([0x80 | ch, key, 0])))
            ev.append((t + SLOT - 0.05, bytes([0xB0 | ch, 120, 0])))
            slots.append(on)
            t += SLOT
    ev.sort(key=lambda e: e[0])
    body, last = b'', 0
    for tt, m in ev:
        tk = int(round(tt * 960))
        body += vlq(tk - last) + smf_event(m)
        last = tk
    body += b'\x00\xff\x2f\x00'
    fd, mid = tempfile.mkstemp(suffix='.mid', dir=tmp)
    os.close(fd)
    wav = mid[:-4] + '.wav'
    open(mid, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480) + b'MTrk' + struct.pack('>I', len(body)) + body)
    subprocess.run([CLI, '--rom-dir', ROMS, '--device', 'sc8850', '--reset', 'gs', '--sample-rate', str(SR), '--bits', '32',
                    '--limiter', 'off', '--overwrite', '--quiet', '--tail-ms', '300', '--output', wav, mid],
                   check=True, capture_output=True)
    sr, x = wavfile.read(wav)
    os.remove(wav)
    os.remove(mid)
    x = x.astype(np.float64)
    segs = [x[int((on + OFFSET - 0.01) * SR):int((on + OFFSET + SLOT - 0.45) * SR)] for on in slots]
    return [(segs[2 * i], segs[2 * i + 1]) for i in range(len(tests))]


def features(x):
    """Level (dB), balance (dB R-L), spectral centroid (Hz), pitch (Hz, autocorrelation), and the
    level after 0.5 s relative to the first 0.2 s (envelope)."""
    if np.abs(x).max() == 0:
        return None
    m = x.mean(axis=1)
    lv = lambda s: 10 * np.log10(np.mean(s ** 2) + 1e-30)
    head = x[:int(0.2 * SR)]
    spec = np.abs(np.fft.rfft(m[:8192] * np.hanning(min(8192, len(m)))[:len(m[:8192])], 8192))
    f = np.fft.rfftfreq(8192, 1 / SR)
    cen = float((spec * f).sum() / (spec.sum() + 1e-30))
    seg = m[int(0.05 * SR):int(0.25 * SR)]
    ac = np.correlate(seg, seg, 'full')[len(seg) - 1:]
    lo, hi = int(SR / 2000), int(SR / 40)
    lag = lo + int(np.argmax(ac[lo:hi])) if len(ac) > hi else 0
    return {'levelDb': lv(x), 'balanceDb': lv(x[:, 1]) - lv(x[:, 0]), 'centroid': cen,
            'pitchHz': SR / lag if lag else 0.0, 'envDb': lv(x[int(0.5 * SR):int(0.7 * SR)]) - lv(head)}


def compare(base, probe):
    """What changed: None when bit-identical, else feature differences."""
    if base.shape == probe.shape and np.array_equal(base, probe):
        return None
    fb, fp = features(base), features(probe)
    if fb is None or fp is None:
        return {'silent': fp is None, 'baseSilent': fb is None}
    cents = 1200 * np.log2(fp['pitchHz'] / fb['pitchHz']) if fb['pitchHz'] and fp['pitchHz'] else 0.0
    return {'level': round(fp['levelDb'] - fb['levelDb'], 2), 'balance': round(fp['balanceDb'] - fb['balanceDb'], 2),
            'centroid': round(fp['centroid'] / max(fb['centroid'], 1), 3), 'cents': round(float(cents), 1),
            'envelope': round(fp['envDb'] - fb['envDb'], 2)}


def run(tests, jobs=8, batch=40):
    tmp = tempfile.mkdtemp()
    batches = [tests[i:i + batch] for i in range(0, len(tests), batch)]
    out = []
    with ThreadPoolExecutor(jobs) as ex:
        for res in ex.map(lambda b: render(b, tmp), batches):
            out += [compare(b, p) for b, p in res]
    return out
