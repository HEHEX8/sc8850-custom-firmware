#!/usr/bin/env python3
"""Hardware test for bug candidate #15 (SERV voice-control rate under load): a test SMF and the analysis of
its recording.

The SC-8850 computes LFOs once per SERV pass (nominal 10 ms) and writes the new pitch to the XP chip, so a
probe tone with deep vibrato changes pitch in steps, one per pass. The SMF plays the probe alone (0-6 s),
then with load (6-12 s: 13 parts x 8 held Strings notes at volume 0, inaudible but processed), then alone
again (12-16 s). The analysis tracks the probe's instantaneous frequency and reports the step intervals per
section; in the emulator they match the SERV pass intervals of the trace.

    local/venv/bin/python tools/hwtest/sc8850_hwtest_servrate.py make local/hwtest/SC8850_SERV_RATE.mid
    local/venv/bin/python tools/hwtest/sc8850_hwtest_servrate.py emu  local/hwtest/SC8850_SERV_RATE_emu.wav
    local/venv/bin/python tools/hwtest/sc8850_hwtest_servrate.py analyze RECORDING.wav
"""
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401

TPQ, TEMPO = 480, 500000           # 1 tick = 1/960 s
PROBE_KEY = 0x48                   # C5 (523 Hz)
SECTIONS = [('alone', 1.0, 6.0), ('load', 7.0, 12.0), ('alone again', 13.0, 16.0)]


def events():
    """[(seconds, bytes)]"""
    ev = [(0.0, bytes.fromhex('f04110421240007f0041f7'))]                 # GS reset
    t = 0.5
    # probe: SC-55 map Sine Wave (CC0 8, CC32 1, PC 81), dry (reverb / chorus / delay sends 0)
    ev += [(t, bytes([0xb0, 0, 8])), (t, bytes([0xb0, 32, 1])), (t, bytes([0xc0, 80])), (t, bytes([0xb0, 7, 120])),
           (t, bytes([0xb0, 10, 64])), (t, bytes([0xb0, 91, 0])), (t, bytes([0xb0, 93, 0])), (t, bytes([0xb0, 94, 0]))]
    # vibrato: NRPN 01 08 rate (+), 01 09 depth (max), 01 0a delay (0)
    for msb, lsb, val in ((1, 8, 90), (1, 9, 100), (1, 10, 0)):
        ev += [(t, bytes([0xb0, 0x63, msb])), (t, bytes([0xb0, 0x62, lsb])), (t, bytes([0xb0, 0x06, val]))]
    ev.append((t, bytes([0xb0, 1, 0])))                                    # (vibrato from the NRPN only)
    loadch = [c for c in range(1, 16) if c != 9][:13]
    for c in loadch:
        ev += [(t, bytes([0xc0 | c, 48])), (t, bytes([0xb0 | c, 7, 0]))]
    ev.append((1.0, bytes([0x90, PROBE_KEY, 110])))
    for c in loadch:
        for k in range(8):
            ev.append((6.0, bytes([0x90 | c, 36 + k * 5 + c, 100])))
    for c in loadch:
        for k in range(8):
            ev.append((12.0, bytes([0x80 | c, 36 + k * 5 + c, 0])))
    ev.append((16.5, bytes([0x80, PROBE_KEY, 0])))
    ev.append((17.5, b''))
    return sorted(ev, key=lambda e: e[0])


def vlq(n):
    out = [n & 0x7f]
    n >>= 7
    while n:
        out.insert(0, (n & 0x7f) | 0x80)
        n >>= 7
    return bytes(out)


def make(path):
    trk, last = bytearray(b'\x00\xff\x51\x03' + TEMPO.to_bytes(3, 'big')), 0
    for sec, m in events():
        tick = int(round(sec * 1e6 / TEMPO * TPQ))
        if m:
            trk += vlq(tick - last)
            trk += (b'\xf0' + vlq(len(m) - 1) + m[1:]) if m[0] == 0xf0 else m
            last = tick
    trk += vlq(int(round(17.5 * 1e6 / TEMPO * TPQ)) - last) + b'\xff\x2f\x00'
    data = b'MThd' + struct.pack('>IHHH', 6, 0, 1, TPQ) + b'MTrk' + struct.pack('>I', len(trk)) + trk
    open(path, 'wb').write(data)


def emu(out_wav, prefix=()):
    import xp_probe as X
    import smf_to_xptrace as S
    import sc8850_latency as LT
    tmp = tempfile.mkdtemp()
    mid = os.path.join(tmp, 't.mid')
    make(mid)
    lines = list(prefix) + S.script(mid, tail=0.0).lines
    raw = os.path.join(tmp, 'a.raw')
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 'tr'), raw], input='\n'.join(lines) + '\n', text=True,
                       capture_output=True, env=dict(os.environ, XPTRACE_WRITEPC='1004cf8 1004cfa'))
    serv = np.array([int(x.split()[1]) for x in p.stderr.splitlines() if x.startswith('W ') and x.split()[5] == LT.SERV_MARK])
    a = np.fromfile(raw, np.float32).reshape(-1, 2)
    v = (np.clip(a, -1, 1) * 32767).astype('<i2').tobytes()
    with open(out_wav, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(v)) + b'WAVE' + struct.pack('<4sIHHIIHH', b'fmt ', 16, 1, 2, 32000, 128000, 4, 16)
                + b'data' + struct.pack('<I', len(v)) + v)
    t0 = 10 * 32000 + int(0.1 * 32000)      # boot + the script's first wait (smf_to_xptrace starts with 0.1 s)
    return (serv - t0) / 32000.0


def read_wav(path):
    d = open(path, 'rb').read()
    p, fmt, data = 12, None, None
    while p < len(d):
        cid, n = d[p:p + 4], struct.unpack('<I', d[p + 4:p + 8])[0]
        if cid == b'fmt ':
            fmt = struct.unpack('<HHIIHH', d[p + 8:p + 24])
        elif cid == b'data':
            data = d[p + 8:p + 8 + n]
        p += 8 + n + (n & 1)
    ch, sr, bits = fmt[1], fmt[2], fmt[5]
    if fmt[0] == 3 or bits == 32 and fmt[0] == 0xfffe:
        x = np.frombuffer(data, '<f4')
    elif bits == 16:
        x = np.frombuffer(data, '<i2') / 32768.0
    elif bits == 24:
        b = np.frombuffer(data, np.uint8).reshape(-1, 3)
        x = ((b[:, 0].astype(np.int32) | (b[:, 1].astype(np.int32) << 8) | (b[:, 2].astype(np.int32) << 16)) << 8 >> 8) / 8388608.0
    else:
        x = np.frombuffer(data, '<i4') / 2147483648.0
    return x.reshape(-1, ch).mean(axis=1), sr


def start_time(x, sr):
    """The probe's onset (first sample above -40 dBFS): the recording's t = 1.0 s of the SMF."""
    i = np.argmax(np.abs(x) > 0.01)
    return i / sr - 1.0


def inst_freq(x, sr, f0):
    """Instantaneous frequency of the probe's fundamental around f0: complex demodulation, then a 6th-order
    250 Hz low-pass run both ways (keeps the vibrato and its steps, removes the harmonics f0 away)."""
    from scipy.signal import butter, sosfiltfilt
    n = np.arange(len(x))
    z = x * np.exp(-2j * np.pi * f0 * n / sr)
    sos = butter(6, 250, fs=sr, output='sos')
    z = sosfiltfilt(sos, z.real) + 1j * sosfiltfilt(sos, z.imag)
    return f0 + np.gradient(np.unwrap(np.angle(z))) * sr / (2 * np.pi)


def update_period(x, sr, t0, t1):
    """The probe's pitch moves in short ramps toward each new LFO value and rests until the next one: the
    starts of those ramps are the voice-control passes. Returns the intervals (ms) between ramp starts."""
    off = start_time(x, sr)
    a, b = int((t0 + off) * sr), int((t1 + off) * sr)
    seg = x[a:b]
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
    fr = np.fft.rfftfreq(len(seg), 1 / sr)
    f0 = fr[np.argmax(spec * (fr > 100) * (fr < 2000))]
    f = inst_freq(x[a - sr // 10:b + sr // 10], sr, f0)[sr // 10:sr // 10 + (b - a)]
    k = max(1, sr // 1000)
    v = np.convolve(np.abs(np.diff(f)), np.ones(k) / k, 'same')
    thr = 0.25 * np.percentile(v, 99)
    on = np.flatnonzero((v[1:] >= thr) & (v[:-1] < thr)) + 1
    starts = []
    for i in on:
        if not starts or i - starts[-1] > 0.004 * sr:
            starts.append(i)
    d = np.diff(starts) / sr * 1000
    return d, f0


def analyze(path):
    x, sr = read_wav(path)
    res = {}
    for name, t0, t1 in SECTIONS:
        d, f0 = update_period(x, sr, t0, t1)
        res[name] = d
        print(f'{name:12s} pitch-step intervals ms: median {np.median(d):5.1f}  25% {np.percentile(d, 25):5.1f}  '
              f'75% {np.percentile(d, 75):5.1f}  ({len(d)} steps, probe {f0:.0f} Hz)')
    return res


if __name__ == '__main__':
    cmd = sys.argv[1]
    if cmd == 'make':
        make(sys.argv[2])
    elif cmd == 'emu':
        prefix = open(sys.argv[3]).read().splitlines() if len(sys.argv) > 3 else []
        serv = emu(sys.argv[2], prefix)
        for name, t0, t1 in SECTIONS:
            d = np.diff(serv[(serv >= t0) & (serv < t1)]) * 1000
            print(f'{name:12s} SERV pass intervals (trace) ms: median {np.median(d):5.1f}  mean {d.mean():5.1f}  90% {np.percentile(d, 90):5.1f}')
        analyze(sys.argv[2])
    elif cmd == 'analyze':
        analyze(sys.argv[2])
