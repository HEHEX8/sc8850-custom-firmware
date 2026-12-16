#!/usr/bin/env python3
"""Decodes the SC-8850 tone partial parameters (0x6e bytes each) by changing one byte at a
time in the data ROM and reading what the firmware then programs into the XP voices
(tools/common/xp_probe.py). Nothing is fitted to audio: each byte is identified by the register it
moves (pitch, filter cutoff/Q, amplitude, amp modulation, mixer/pan, wave address).

    local/venv/bin/python tools/rom/sc8850_tone_decode.py sweep  --tone 81 > local/definitions/partial_sweep.txt
"""
import argparse
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

DATA = X.ROMS + '/sc8850_data.bin'
MAP = os.path.join(X.ROOT, 'local', 'rom', '8850map.json')
QUAD = 0xa5100          # 4-partial tones: name, 0x24 header, 4 partials (0x1e8 each); 128 of them up to 0xb4500
QUAD_SIZE = 0x1e8
PROGRAMS = 0xfc4ce      # program tables: 0x100 each, a u16 per program (see program_entry)
SELECT = 0x109dce       # 128 bytes: LSB -> map id; then 128 bytes per map id: MSB -> program table (FF = none)
FIELDS = ['pitch', 'tvfF', 'tvfQ', 'amp', 'ampMod', 'tvaGain', 'mix0', 'mix1', 'wave', 'filter', 'addr']
TIMES = (0.005, 0.02, 0.05, 0.1, 0.2, 0.4, 0.7, 0.95)      # after note-on (s); plus the same after note-off
HOLD, TAIL, SNAP = 1.0, 0.6, 64


def rom():
    return open(DATA, 'rb').read()


def program_entry(d, lsb, msb, program):
    """The firmware's tone reference for a bank select + program change: < 0x4000 a 2-partial record
    (0x100 + 0x100 n), 0x4000|n the 4-partial record at QUAD + QUAD_SIZE n, 0x6000|n a legato pair,
    FFFF none (the program table path the firmware follows, checked on the emulator)."""
    t = d[SELECT + 0x80 * (1 + d[SELECT + lsb]) + msb]
    if t == 0xff:
        return 0xffff
    o = PROGRAMS + 0x100 * t + 2 * program
    return int.from_bytes(d[o:o + 2], 'big')


def live_partials(d, tone):
    """Data ROM offsets of the partials the firmware plays for a tone of local/rom/8850map.json."""
    v = program_entry(d, tone['lsb'], tone['msb'], tone['program'])
    if v & 0xe000 == 0x4000:
        # a 4-partial tone: the firmware reads only this record (its 0x100-table namesakes are
        # never read); partials at +0x30, 0x6e apart, FFFF multisample = unused
        a = QUAD + (v & 0x1fff) * QUAD_SIZE
        return [p for p in (a + 0x30 + k * 0x6e for k in range(4)) if d[p + 2:p + 4] != b'\xff\xff']
    if tone['records'] == 1:
        base = X.TONES + tone['record'] * X.TONE_SIZE
        return [base + b for b in X.PARTIALS if d[base + b + 2:base + b + 4] != b'\xff\xff']
    name = tone['name'].ljust(12).encode()
    ms = [p['multisample'] for p in tone['partials']]
    for i in range(128):
        a = QUAD + i * 0x1e8
        parts = [a + 0x30 + k * 0x6e for k in range(4)]
        if d[a:a + 12] == name and [int.from_bytes(d[p + 2:p + 4], 'big') for p in parts][:len(ms)] == ms:
            return parts
    # not in the 4-partial table: the record pair of the 0x100 table
    out = []
    for rec in (tone['record'], tone['record'] + 1):
        base = X.TONES + rec * X.TONE_SIZE
        out += [base + b for b in X.PARTIALS if d[base + b + 2:base + b + 4] != b'\xff\xff']
    return out


def tone_header(d, tone):
    """The 0x18-byte tone header (tone level, LFO1...) of the record the tone's partials are in: 0x0c
    after the start of a 2-partial record (0x100 + 0x100 n) or of a 4-partial one (QUAD + QUAD_SIZE n)."""
    a = live_partials(d, tone)[0]
    if QUAD <= a < 0xb4500:
        base = QUAD + (a - QUAD) // QUAD_SIZE * QUAD_SIZE
    else:
        base = X.TONES + (a - X.TONES) // X.TONE_SIZE * X.TONE_SIZE
    return d[base + 0x0c:base + 0x24]


def find_tone(program, lsb=4, msb=0):
    return next(t for t in json.load(open(MAP)) if (t['program'], t['lsb'], t['msb']) == (program, lsb, msb))


def experiment(tone, patches, key=60, vel=100, hold=HOLD, tail=TAIL):
    s = X.Script()
    for a, b in patches:
        s.rompatch(a, b)
    s.reset()
    s.program(0, tone['msb'], tone['lsb'], tone['program'])
    s.snap(SNAP)
    s.note(0, key, vel, hold, tail, 'n')
    return s


def features(seg):
    """Per voice (in voice order): the registers at TIMES after note-on and after note-off."""
    out = []
    on, off = seg['on'], seg['off']
    for kv in sorted(seg['snaps']):
        r = seg['snaps'][kv]
        rows = []
        for base in (on, off):
            for t in TIMES:
                i = np.searchsorted(r[:, 0], base + int(t * X.SR))
                rows.append(r[min(i, len(r) - 1), 1:] if len(r) else np.zeros(len(FIELDS), np.int64))
        out.append(np.array(rows))
    return out


def diff(fa, fb):
    """Fields that differ between two feature sets (any voice, any time)."""
    if len(fa) != len(fb):
        return {'voices': (len(fa), len(fb))}
    changed = {}
    for va, vb in zip(fa, fb):
        for j, name in enumerate(FIELDS):
            if not np.array_equal(va[:, j], vb[:, j]):
                d = vb[:, j].astype(float) - va[:, j].astype(float)
                k = int(np.argmax(np.abs(d)))
                changed.setdefault(name, (k, int(va[k, j]), int(vb[k, j])))
    return changed


def sweep(a):
    d = rom()
    tone = find_tone(a.tone, a.lsb)
    parts = live_partials(d, tone)
    p0 = parts[0]
    base = X.run(experiment(tone, []))[0]['n']
    fb = features(base)
    jobs, labels = [], []
    for off in range(0x6e):
        v = d[p0 + off]
        for nv in sorted({(v + 16) & 0xff, (v - 16) & 0xff, 0x00, 0x7f} - {v}):
            jobs.append(experiment(tone, [(p0 + off, [nv])]))
            labels.append((off, v, nv))
    res = X.run_many(jobs, a.jobs)
    print(f'# tone {tone["name"]} (program {tone["program"]}), partial 0 at {p0:#x}; '
          f'field = (time index: 0-7 after on, 8-15 after off; base, probe)')
    for (off, v, nv), (segs, _) in zip(labels, res):
        seg = segs.get('n')
        ch = diff(fb, features(seg)) if seg else {'no note': True}
        print(f'{off:02x} {v:02x}->{nv:02x}  ' + ('  '.join(f'{k}{val}' for k, val in ch.items()) if ch else '-'))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['sweep'])
    ap.add_argument('--tone', type=int, default=81)
    ap.add_argument('--lsb', type=int, default=4)
    ap.add_argument('--jobs', type=int, default=8)
    a = ap.parse_args()
    {'sweep': sweep}[a.mode](a)


if __name__ == '__main__':
    main()


def probe(tone, patches, key=60, vel=100, hold=1.0, tail=0.5, snap=False):
    """One note with the write log on (snapshots only if asked)."""
    s = experiment(tone, patches, key=key, vel=vel, hold=hold, tail=tail)
    s.lines.insert(len(s.lines) - 5, 'writes 1')
    if not snap:
        s.lines = [l for l in s.lines if not l.startswith('snap')]
    return s


def env_after(seg, bank, voice=None):
    """(t after note-on, value) plus the note-off time (s)."""
    t, v = X.envelope(seg, bank, voice)
    return t, v, (seg['off'] - seg['on']) / X.SR
