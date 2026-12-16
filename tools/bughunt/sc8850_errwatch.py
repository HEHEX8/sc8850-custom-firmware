#!/usr/bin/env python3
"""Detects the SC-8850 firmware's own error reports while the emulator plays MIDI: the assertion
messages (parameter not found / over range, icon number invalid / not found, NULL pointer) are
format templates the firmware copies to RAM 0x10602c0-0x10603b0 at boot and only reads when an
assertion fires; the alert definitions (SYSTEM ERROR!, MIDI Buffer Full!, MIDI Offline!, BULK DATA
Load Error!, BULK DATA DEVICE ID Error!, No Drum Set) sit at RAM 0x1060184-0x1060298.
A read of either range by firmware code = an error report.
The status popups of the MIDI / USB input (MIDI Buff. Full, MIDI Off Line, ..., No Drum Set) take another path that reads
neither range: 0x289554 hands a string of program ROM 0x2782e8-0x2783a6 to 0x2950aa, which stores its address as the
current popup at RAM 0x1060298; that write is watched and reported as ('popup', text) (the ordinary USB On Line,
Completed. and User Inst Writing... are left out).
On top of that, 'rangescan' calls the firmware's own value getter (0x296d52) and range lookup
(0x297ce4) for every parameter ID x sub-number (part) at the end of the run, so an out-of-range
state is caught even when no screen ever draws that parameter (the 0x296d0a assertion only fires
from display code); those hits are reported as ('range', 'pid/sub value [lo,hi]').
CPU error exceptions (illegal instruction, slot illegal, CPU/DMA address error, TRAPA) and resets
(XPTRACE_EXC) are reported as ('exception', 'vec N @pc'); normal operation takes none.

    from sc8850_errwatch import run_watch
    hits, screen0 = run_watch(['midi f0 43 10 4c 00 00 7e 00 f7', 'wait 16000', ...])
"""
import collections
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

TEMPLATES = (0x10602c0, 0x10603b0)
ALERTS = (0x1060184, 0x1060298)
# exact byte spans of the templates (RAM copy of program ROM 0x29d718-0x29d800); the words
# between them (0x1060342-0x1060349) are ordinary variables
NAMES = [(0x10602c0, 0x10602e5, 'icon number invalid'), (0x10602e5, 0x1060321, 'icon number not found'),
         (0x1060321, 0x1060342, 'NULL pointer'), (0x106034a, 0x1060379, 'parameter not found'),
         (0x1060379, 0x10603a9, 'parameter over range')]
# one write watch covers both the screen request word (0x105fe6e, 0 = screen 0) and the current popup (0x1060298)
SCREEN, POPUP = 0x105fe6e, 0x1060298
WRITEPC = f'{SCREEN:x} {POPUP + 4:x}'
# the popup strings (program ROM, the same in the custom builds); None = an ordinary message, not reported
POPUPS = {0x2782e8: 'MIDI Off Line', 0x2782fb: 'MIDI Buff. Full', 0x27830e: 'MIDI Hardware Err', 0x278321: 'Checksum Error',
          0x278334: 'USB Off Line', 0x278347: None, 0x27835a: 'USB Hardware Error', 0x27836d: 'No Instrument',
          0x278380: 'No Drum Set', 0x278393: None, 0x2783a6: None}


def classify(addr):
    if ALERTS[0] <= addr < ALERTS[1]:
        return 'alert #%d' % ((addr - 0x1060190) // 44) if addr >= 0x1060190 else 'alert'
    for a, b, n in NAMES:
        if a <= addr < b:
            return n
    return None


def watch_writes(stderr):
    """From the driver's stderr with XPTRACE_WRITEPC=WRITEPC: (Counter of ('popup', text), whether screen 0 was requested)."""
    kinds, screen0 = collections.Counter(), False
    for l in stderr.splitlines():
        if not l.startswith('W '):
            continue
        f = l.split()
        a, v = int(f[2], 16), int(f[4], 16)
        if a == SCREEN and v == 0:
            screen0 = True
        elif a == POPUP and f[3] == '4' and v:
            text = POPUPS.get(v, f'unknown popup {v:x}')
            if text:
                kinds[('popup', text)] += 1
    return kinds, screen0


def run_watch(lines, env=None, extra_wait=32000, scan=True):
    """Runs the script; returns (Counter of error kinds read, whether screen 0 was requested)."""
    tr = tempfile.mktemp()
    e = dict(os.environ, XPTRACE_READPC=f'{ALERTS[0]:x} {TEMPLATES[1]:x}', XPTRACE_WRITEPC=WRITEPC, XPTRACE_EXC='1')
    e.update(env or {})
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(['writes 0'] + list(lines) + [f'wait {extra_wait}', 'readpc 0 0'] + (['rangescan 0 400 0 63', 'rangescan 900 930 0 0'] if scan else [])) + '\n',
                       text=True, capture_output=True, env=e)
    kinds = collections.Counter()
    if os.path.exists(tr):
        for l in open(tr):
            if l.startswith('P '):
                _, a, pc, n = l.split()
                a = int(a, 16)
                k = classify(a)
                if k:
                    kinds[(k, pc)] += int(n)
        os.remove(tr)
    for l in p.stdout.splitlines():
        if l.startswith('R '):
            pid, sub, v, lo, hi = map(int, l.split()[1:6])
            kinds[('range', f'{pid}/{sub} {v} [{lo},{hi}]' + (' hang' if 'hang' in l else ''))] += 1
    for l in p.stderr.splitlines():
        if l.startswith('X '):
            _, _, v, pc = l.split()
            kinds[('exception', f'vec {v} @{pc}')] += 1
    popups, screen0 = watch_writes(p.stderr)
    kinds.update(popups)
    return kinds, screen0
