#!/usr/bin/env python3
"""Runs a MIDI updater (erase.mid + block SMFs) through the emulator the way the module takes it:
power on holding [F2][EDIT][EXIT][MUTE] (program flash) or [F3][EDIT][EXIT][MUTE] (data flash), DIN
MIDI IN 2 (SCI1; Roland readme: MIDI IN 2, rear switch MIDI), the unlock message, then every block at its SMF timing; dumps the flash and compares it
with the expected image, captures the LCD, and optionally reboots and runs a follow-up script.

    local/venv/bin/python tools/firmware/sc8850_updater_emu.py UPDATER_DIR EXPECTED.bin OUT_DIR [--device program|data] [--after SCRIPT]
"""
import argparse
import glob
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from smf_to_xptrace import events  # noqa: E402

BTN = {n: i for i, n in enumerate('Edit PartLeft PartRight Drum Variation Instrument Effects Exit Enter Shift Solo Mute Dec Inc F1 F2 F3 F4'.split())}


def smf_lines(path):
    ev, tempos, div = events(path)
    tmap = sorted(tempos)

    def sec(tick):
        t, last, tempo = 0.0, 0, 500000
        for tk, tp in tmap:
            if tk > tick:
                break
            t += (tk - last) / div * tempo / 1e6
            last, tempo = tk, tp
        return t + (tick - last) / div * tempo / 1e6
    out, cur = [], 0
    for tick, m, _ in ev:
        smp = int(round(sec(tick) * 32000))
        if smp > cur:
            out.append(f'wait {smp - cur}')
            cur = smp
        out.append('midi ' + m.hex(' '))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('updater')
    ap.add_argument('expected')
    ap.add_argument('out')
    ap.add_argument('--device', default='program')
    ap.add_argument('--after', help='file with xptrace script lines to run after the reboot')
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    keys = ('F2' if a.device == 'program' else 'F3', 'Edit', 'Exit', 'Mute')
    bitmap = sum(1 << BTN[k] for k in keys)
    lines = ['wait 64000', f"lcd {a.out}/1_password.pbm"]
    lines += smf_lines(os.path.join(a.updater, 'erase.mid')) + ['wait 96000', f"lcd {a.out}/2_erased.pbm"]
    for f in sorted(glob.glob(os.path.join(a.updater, 'p*.mid'))):
        lines += smf_lines(f) + ['wait 3200']
    lines += ['wait 320000', f"lcd {a.out}/3_done.pbm", f"dumpflash {'prog' if a.device == 'program' else 'data'} {a.out}/flash.bin", 'reboot', 'wait 320000', f"lcd {a.out}/4_rebooted.pbm"]
    if a.after:
        lines += [l.rstrip('\n') for l in open(a.after) if l.strip()]
    env = dict(os.environ, XPTRACE_DIN='1', XPTRACE_SCIPORT='1', XPTRACE_BOOTSCAN='1', XPTRACE_BOOTALL='1', XPTRACE_BOOTBUTTONS='%x' % bitmap)
    if a.device == 'data':
        env['XPTRACE_DATAFLASH'] = '1'
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(a.out, 'trace'), os.path.join(a.out, 'audio.raw')],
                       input='\n'.join(lines) + '\n', text=True, capture_output=True, env=env)
    got = open(os.path.join(a.out, 'flash.bin'), 'rb').read()
    want = open(a.expected, 'rb').read()
    diff = sum(1 for x, y in zip(got, want) if x != y)
    print(f'flash vs expected: {diff} bytes differ ({len(got)} / {len(want)} bytes)')
    open(os.path.join(a.out, 'stdout.txt'), 'w').write(r.stdout)


if __name__ == '__main__':
    main()
