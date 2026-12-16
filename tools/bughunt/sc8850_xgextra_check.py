#!/usr/bin/env python3
"""Checks the XG extras (tools/custom/sc8850_xgextra.py) in the emulator: storage of the part / drum parameters, neutral after a GS
reset, Velocity Limit dropping notes, drum Pitch Fine / Cutoff / Resonance / EG and the part Pitch EG changing the voice registers.

    SC8850_ROMS=roms_dir local/venv/bin/python tools/bughunt/sc8850_xgextra_check.py
"""
import os
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_xgextra as XE  # noqa: E402

XG_ON = bytes.fromhex('f043104c00007e00f7')
GS_RESET = bytes.fromhex('f041104212400000417ff7')


def xg(addr, data):
    return bytes([0xf0, 0x43, 0x10, 0x4c] + list(addr) + list(data) + [0xf7])


def dump(lines):
    tmp = tempfile.mkdtemp()
    tr, ram = os.path.join(tmp, 't.trace'), os.path.join(tmp, 'ram.bin')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines + ['dumpram ' + ram]) + '\n', text=True, check=True,
                   capture_output=True, env=dict(os.environ, XPTRACE_EXC='1'))
    return open(ram, 'rb').read()


def ram(d, a, n):
    return d[a - 0x1000000:a - 0x1000000 + n]


def check_storage():
    s = X.Script()
    s.midi(XG_ON); s.wait(0.5)
    for lo, v in zip(range(0x69, 0x6f), (0x7f, 0x10, 0x20, 0x30, 0x40, 0x50)):
        s.midi(xg([0x08, 0x00, lo], [v]))
    for pp, v in zip((0x01, 0x0b, 0x0c, 0x0d, 0x0e, 0x0f), (0x11, 0x22, 0x33, 0x44, 0x55, 0x66)):
        s.midi(xg([0x30, 0x24, pp], [v]))
    s.midi(xg([0x31, 0x25, 0x00], range(0x10, 0x20)))            # bulk, setup 1, key 37: the chain through the stubs
    s.wait(0.3)
    d = dump(s.lines)
    magic = int.from_bytes(ram(d, XE.MAGIC_AT, 4), 'big')
    part1 = list(ram(d, XE.XTRA_PART + 8 * 1, 6))                 # XG part 00 -> internal index 1
    drum0 = list(ram(d, XE.XTRA_DRUM + 36 * 8, 6))
    drum1 = list(ram(d, XE.XTRA_DRUM + 0x400 + 37 * 8, 6))
    ok = magic == XE.MAGIC and part1 == [0x40, 0x50, 0x7f, 0x10, 0x20, 0x30] and drum0 == [0x11, 0x22, 0x33, 0x44, 0x55, 0x66] \
        and drum1 == [0x11, 0x1b, 0x1c, 0x1d, 0x1e, 0x1f]
    print('storage:', 'OK' if ok else 'FAIL', hex(magic), part1, drum0, drum1)
    s.midi(GS_RESET); s.wait(0.5)
    d = dump(s.lines)
    neutral = list(ram(d, XE.XTRA_PART, 16)) == ([1, 0x7f] + [0x40] * 4 + [0xff] * 2) * 2 and \
        set(ram(d, XE.XTRA_DRUM, 0x2000)) == {0x40} and int.from_bytes(ram(d, XE.MAGIC_AT, 4), 'big') == XE.MAGIC
    print('neutral after GS reset:', 'OK' if neutral else 'FAIL')
    return ok and neutral


def play(setup, notes):
    """setup: list of MIDI messages after XG On; notes: [(label, ch, key, vel)] -> segments"""
    s = X.Script()
    s.midi(XG_ON); s.wait(0.5)
    for m in setup:
        s.midi(m)
    s.wait(0.2)
    s.snap(160)
    for label, ch, key, vel in notes:
        s.note(ch, key, vel, 0.4, 0.3, label)
    segs, _ = X.run(s)
    return segs


def first_voice(seg):
    k = sorted(seg['snaps'], key=lambda kv: seg['snaps'][kv][0, 0])[0]
    return seg['snaps'][k]


def check_velocity():
    n = {}
    for label, vel in (('low', 50), ('in', 80), ('high', 110)):       # one run each: a dropped note must not inherit the previous note's release
        segs = play([xg([0x08, 0x00, 0x6d], [0x40]), xg([0x08, 0x00, 0x6e], [0x60])], [(label, 0, 60, vel)])
        n[label] = len(segs[label]['writes'])
    ok = n['low'] == 0 and n['in'] > 0 and n['high'] == 0
    print('velocity limit 64-96:', 'OK' if ok else 'FAIL', n)
    return ok


def check_drum():
    base = play([], [('k', 9, 36, 100)])
    fine = play([xg([0x30, 0x24, 0x01], [0x7f])], [('k', 9, 36, 100)])
    cut = play([xg([0x30, 0x24, 0x0b], [0x7f])], [('k', 9, 36, 100)])
    res = play([xg([0x30, 0x24, 0x0c], [0x7f])], [('k', 9, 36, 100)])
    atk = play([xg([0x30, 0x24, 0x0d], [0x7f])], [('k', 9, 36, 100)])
    b, f, c, r, a = (first_voice(x['k']) for x in (base, fine, cut, res, atk))
    dp = f[0, 1] - b[0, 1]
    df = c[:3, 2].max() - b[:3, 2].max()
    dq = r[:3, 3].max() - b[:3, 3].max()
    # attack: the amp rise is slower
    ta = next((i for i in range(len(a)) if a[i, 4] >= b[:, 4].max() * 0.9), len(a))
    tb = next((i for i in range(len(b)) if b[i, 4] >= b[:, 4].max() * 0.9), len(b))
    ok = 700 < dp < 1000 and df > 0 and dq != 0 and ta > tb
    print('drum key 36:', 'OK' if ok else 'FAIL', f'fine +63 c -> pitch {dp:+d} units (expect ~860), cutoff +63 -> tvfF {df:+d}, reso +63 -> tvfQ {dq:+d}, attack +63 -> 90 % amp at {ta} vs {tb} snaps')
    return ok


def check_peg(program):
    base = play([bytes([0xc0, program])], [('n', 0, 60, 100)])
    peg = play([bytes([0xc0, program]), xg([0x08, 0x00, 0x69], [0x7f]), xg([0x08, 0x00, 0x6a], [0x30])], [('n', 0, 60, 100)])
    b, p = first_voice(base['n']), first_voice(peg['n'])
    n = min(len(p), len(b))
    d = [int(p[i, 1] - b[i, 1]) for i in range(n)]
    ok = 12000 < d[0] < 17000 and abs(d[n - 1]) < d[0] / 4
    print(f'pitch EG (program {program}): ', 'OK' if ok else 'FAIL', f'start {d[0]:+d} units (expect ~+16384 = 12 st), then every 50 ms:', d[::10])
    return ok


if __name__ == '__main__':
    r = [check_storage(), check_velocity(), check_drum(), check_peg(0)]
    print('ALL OK' if all(r) else 'FAILURES')
