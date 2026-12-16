#!/usr/bin/env python3
"""Panel tour: opens every screen and function reachable from the front panel in the emulator (the owner's manual's
screen tables, the SHIFT combinations, the power-on key combinations, the hidden debug screens) and saves one LCD
strip per path, so docs/パネル操作.md can be checked against the firmware.

    local/venv/bin/python tools/common/sc8850_panel_tour.py OUTDIR [--only name,name] [--jobs 7]

OUTDIR gets <name>.png (the screens of that path, top to bottom) and index.txt (name: steps).
Button names are those of sc8850_ui.BTN; 'CursorDown' / 'CursorUp' are the manual's VAR. / INST keys.
"""
import argparse
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_ui import BTN, SR, Ui  # noqa: E402

GSR = 'f0 41 10 42 12 40 00 7f 00 41 f7'
DOWN = ['CursorDown']

# Each path: (name, [step, ...], boot keys or None, MIDI set-up). A step is a button name, a tuple of buttons pressed
# together (all down at the same instant: a 0.05 s gap is not 'together' for ALL / UTIL; SHIFT combinations work either way), ('enc', d), ('hold', name, s), ('wait', s) or 'shot'.
PATHS = [
    ('01_part', ['shot', 'F2', 'shot', 'F1', 'CursorDown', 'shot', 'CursorUp', 'shot', 'InstMap', 'shot', 'InstMap', 'InstMap', 'InstMap', 'shot'], None, []),
    ('02_all_parts', [('PartLeft', 'PartRight'), 'shot', 'F2', 'shot', 'F3', 'shot', 'F4', 'shot', 'InstMap', 'shot', 'Exit', 'shot'], None, []),
    ('03_edit', ['Edit', 'shot', 'F2', 'shot', 'CursorDown', 'shot', 'F3', 'shot', 'F4', 'shot', 'F2', 'shot', 'F3', 'shot',
                 'F4', 'shot', 'F2', 'shot', 'F3', 'shot', 'F4', 'shot'], None, []),
    ('04_edit_all', [('PartLeft', 'PartRight'), 'Edit', 'shot', 'CursorDown', 'shot', 'F2', 'shot', 'Exit', 'Exit', 'Edit',
                     ('PartLeft', 'PartRight'), 'shot', 'F3', 'shot'], None, []),
    ('05_drum', ['Drum', 'shot'] + DOWN * 14 + ['shot'] + DOWN * 5 + ['shot'] + DOWN * 3 + ['shot', 'F2', 'shot', 'Exit', 'F3', 'shot'],
     None, []),
    ('06_effects', ['Effects', 'shot', 'F2', 'shot', 'F3', 'shot', 'F4', 'shot', 'F2', 'shot', 'F3', 'shot', 'F4', 'shot'], None, []),
    ('07_util', [('Edit', 'PartLeft'), 'shot', 'CursorDown', 'shot', 'F2', 'shot', 'CursorDown', 'shot', 'F3', 'shot', 'F4', 'shot'], None, []),
    ('07_util_right', [('Edit', 'PartRight'), 'shot'], None, []),
    ('08_shift', [('Shift', 'PartLeft'), 'shot', 'Exit', ('Shift', 'PartRight'), 'shot', 'Exit', ('Shift', 'CursorDown'), 'shot', 'Exit',
                  ('Shift', 'CursorUp'), 'shot', 'Exit', ('Shift', 'Edit'), 'shot', 'Exit', ('Shift', 'Drum'), 'shot', 'Exit',
                  ('Shift', 'Effects'), 'shot', ('Shift', 'Effects'), 'shot'], None, []),
    ('09_solo_mute', ['Solo', 'shot', 'Solo', 'Mute', 'shot', 'Mute', ('PartLeft', 'PartRight'), 'Mute', 'shot', 'Mute', 'Exit'], None, []),
    ('10_send_value', ['Edit', ('Dec', 'Inc'), 'shot'], None, []),
    ('11_preview', [('hold', 'PreviewPush', 1.0), 'shot', ('hold', 'ValuePush', 1.0), 'shot'], None, []),
    ('12_drum_part', ['PartRight'] * 9 + ['shot', 'CursorUp', 'shot', 'CursorDown', 'shot'], None, []),
    ('13_boot_version', ['shot', 'F2', 'shot', 'F1', 'shot'], ('F3', 'PartLeft', 'Dec'), []),
    ('14_boot_testmode', ['shot', 'F2', 'shot'] + ['F4', 'shot'] * 9, ('F3', 'PartLeft', 'Inc'), []),
    ('17_debug', [('wait', 1), 'shot', 'F4', 'shot', 'F1', 'shot', 'CursorDown', ('enc', 5), 'shot', 'Exit', 'shot', 'F4', 'shot'], None,
     ['f0 43 10 4c 00 00 7e 00 f7', 'b0 00 7e', 'b0 20 00', 'c0 38']),       # stock firmware: bug #10 -> internal error popup
    ('15_boot_updater_prog', ['shot'], ('F2', 'Edit', 'Exit', 'Mute'), []),
    ('16_boot_updater_param', ['shot'], ('F3', 'Edit', 'Exit', 'Mute'), []),
]


def lines_for(steps, setup):
    u = Ui()
    u.wait(1.5)
    for m in setup:
        u.midi(bytes.fromhex(m))
        u.wait(0.2)
    n = 0
    for st in steps:
        if st == 'shot':
            u.shot(f's{n:02d}')
            n += 1
        elif isinstance(st, str):
            u.press(st)
        elif st[0] == 'enc':
            u.encoder(st[1])
        elif st[0] == 'hold':
            u.press(st[1], hold=st[2])
        elif st[0] == 'wait':
            u.wait(st[1])
        else:                                  # pressed together: all down at once (ALL / UTIL need it), up in reverse
            u.lines += [f'button {BTN[b]} 1' for b in st] + [f'wait {int(0.1 * SR)}'] + [f'button {BTN[b]} 0' for b in reversed(st)]
            u.wait(0.3)
    return u


def one(path, out):
    name, steps, boot, setup = path
    u = lines_for(steps, setup)
    env = {}
    if boot:
        env = {'XPTRACE_DIN': '1', 'XPTRACE_BOOTSCAN': '1', 'XPTRACE_BOOTALL': '1',
               'XPTRACE_BOOTBUTTONS': '%x' % sum(1 << BTN[k] for k in boot)}
    d = os.path.join(out, 'work', name)
    u.run(d, env=env)
    os.replace(os.path.join(d, 'shots.png'), os.path.join(out, name + '.png'))
    return name


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--only')
    ap.add_argument('--jobs', type=int, default=7)
    a = ap.parse_args()
    todo = [p for p in PATHS if not a.only or p[0] in a.only.split(',')]
    os.makedirs(a.out, exist_ok=True)
    with ThreadPoolExecutor(a.jobs) as ex:
        for n in ex.map(lambda p: one(p, a.out), todo):
            print(n, flush=True)
    with open(os.path.join(a.out, 'index.txt'), 'w') as f:
        for name, steps, boot, setup in PATHS:
            f.write(f'{name}: boot={boot} setup={setup} steps={steps}\n')


if __name__ == '__main__':
    main()
