#!/usr/bin/env python3
"""Try DSP patches against the idle-DC limit cycle (bug candidate #14) in the emulator: apply host
writes to an XP chip (CRAM 0x2c00 + 2 x slot, PRAM 0x3400 + 4 x slot hi/lo) right after the effect
setup, play a note through reverb / chorus / delay, and report the idle DC 20 s later plus how much
the effect sound changed against the unpatched run (residual of the difference during the note and
its tail, dB re the signal).

    from sc8850_dcfix_try import trial
    trial([(0, 'cram', 95, 0x1fe0)])
"""
import os
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_efx_tables import gs  # noqa: E402


def writes(patches):
    out = []
    for chip, kind, slot, value in patches:
        if kind == 'cram':
            out.append(f'xpwrite {chip} {0x2c00 + 2 * slot:x} {value & 0xffff:x}')
        else:   # pram: high half first (latched), then low half commits
            out += [f'xpwrite {chip} {0x3400 + 4 * slot:x} {(value >> 16) & 0xffff:x}',
                    f'xpwrite {chip} {0x3402 + 4 * slot:x} {value & 0xffff:x}']
    return out


def trial(patches, delay_macro=1, sends=(127, 127, 127), program=0, key=60, seconds=20.0):
    s = X.Script()
    s.wait(0.3)
    s.reset()
    s.program(0, 0, 0, program)
    s.lines += [gs(0x400150, [delay_macro]), 'wait 9600'] + writes(patches) + ['wait 320']
    for cc, v in zip((91, 93, 94), sends):
        s.midi(bytes([0xB0, cc, v]))
    s.note(0, key, 127, 1.0, seconds, 'hit')
    tmp = tempfile.mkdtemp()
    tr, wav = os.path.join(tmp, 't'), os.path.join(tmp, 'w')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr, wav], input='\n'.join(s.lines) + '\n', text=True, capture_output=True)
    on = [int(l.split()[1]) - 320000 for l in open(tr) if l.startswith('#') and l.rstrip().endswith('mark hit')][0]
    a = np.fromfile(wav, np.float32).reshape(-1, 2)
    seg = a[on:on + int((seconds + 1) * 32000)]
    tail = seg[-32000:]
    return seg, float(tail.mean() * 32768 * 256), float(tail.std() * 32768 * 256)


def compare(base, test, seconds=6.0):
    n = int(seconds * 32000)
    b, t = base[:n], test[:n]
    d = t - b
    return 10 * np.log10((d ** 2).mean() / max((b ** 2).mean(), 1e-30))
