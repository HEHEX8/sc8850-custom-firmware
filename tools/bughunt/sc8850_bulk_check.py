#!/usr/bin/env python3
"""バルク・ダンプの往復を確かめる (不具合探し、不具合 #17 の類い): パラメーター ID の表の 1 バイトのパラメーターを
すべて電源投入時の値から動かし (tools/bughunt/sc8850_reset_check.py と同じく、ユーザーの音色バンク / ユーザーのドラム・セット
も含める)、ファームの読み出しの関数 (getter) で全ての値を読み (rangescan all、パート 0-15)、パラメーターのダンプを頼み
(RQ1 0C 00 00、大きさ = ALL / ALL 1 / ALL 2 / 16 パートの GS 1 / GS 2 / USER TONE BANK / USER DRUM SET、説明書 p.242)、
MIDI OUT から取る。次に新しい回で実機を消し (パネルから Initialize All: SHIFT + PART <、
ENTER)、取ったパケットを元の順に送り返し、全ての値をもう一度読む。ダンプが戻さないパラメーターを出す
(ダンプがそもそも運ばないものも出るので、ダンプの表で仕分ける)。

    local/venv/bin/python tools/bughunt/sc8850_bulk_check.py OUT.json [--sizes all,all1] [--gap 0.06]
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_reset_check import SCAN, change_lines, scan  # noqa: E402
from sc8850_ui import BTN, SR  # noqa: E402

SIZES = {'all': 0x000000, 'all1': 0x000001, 'all2': 0x000002, 'gs1': 0x000010, 'gs2': 0x000011,
         'usertone': 0x000100, 'userdrum': 0x000200}


def rq1(size):
    b = [0x0c, 0, 0, (size >> 16) & 0x7f, (size >> 8) & 0x7f, size & 0x7f]
    return 'midi ' + bytes([0xF0, 0x41, 0x10, 0x42, 0x11] + b + [(-sum(b)) & 0x7f, 0xF7]).hex(' ')


def press(*names, hold=0.1, after=0.4):
    return [f'button {BTN[n]} 1' for n in names] + [f'wait {int(hold * SR)}'] + \
           [f'button {BTN[n]} 0' for n in reversed(names)] + [f'wait {int(after * SR)}']


INIT_ALL = press('Shift', 'PartLeft') + press('Enter') + ['wait 160000'] + press('Exit')


def drive(lines, trace=None):
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, trace or '/dev/null'], input='\n'.join(['writes 0', 'wait 48000'] + lines) + '\n',
                       text=True, capture_output=True, timeout=3600)
    vals = {}
    for l in p.stdout.splitlines():
        if l.startswith('R '):
            f = l.split()
            vals[(int(f[1]), int(f[2]))] = int(f[3])
    return vals


def one(size_name, change, gap):
    tr = tempfile.mktemp()
    changed = drive(change + ['wait 32000'] + SCAN + [rq1(SIZES[size_name]), 'wait 2240000', 'midiout'], tr)
    packets = [' '.join(l.split()[3:]) for l in open(tr) if l.startswith('MU') and l.split()[3] == 'f0']
    os.remove(tr)
    back = INIT_ALL[:]
    for pk in packets:
        back += ['midi ' + pk, f'wait {int(gap * SR)}']
    restored = drive(back + ['wait 32000'] + SCAN)
    cleared = drive(INIT_ALL + ['wait 32000'] + SCAN)
    return size_name, len(packets), changed, restored, cleared


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--sizes', default='all,all1,all2,gs1,gs2,usertone,userdrum')
    ap.add_argument('--gap', type=float, default=0.06)
    a = ap.parse_args()
    ids = json.load(open('local/definitions/rom_param_ids.json'))
    names = {e['id']: e['address'] for e in ids}
    power = scan([])
    change = change_lines(ids, power) + ['wait 3200']
    out = {}
    with ThreadPoolExecutor(4) as ex:
        for name, n, changed, restored, cleared in ex.map(lambda s: one(s, change, a.gap), a.sizes.split(',')):
            moved = {k for k in changed if cleared.get(k) != changed[k]}
            bad = sorted((k, changed[k], restored.get(k)) for k in moved if restored.get(k) != changed[k])
            byid = {}
            for (pid, sub), x, y in bad:
                byid.setdefault(pid, []).append(f'{sub}: {x}->{y}' + (' (cleared value)' if y == cleared.get((pid, sub)) else ''))
            out[name] = {'packets': n, 'moved': len(moved), 'notRestored': {str(p): {'address': names.get(p, '?'), 'parts': v} for p, v in byid.items()}}
            print(f'{name}: パケット {n} 個、Initialize All と違う値 {len(moved)} 個、戻らないもの {len(bad)} 個 (パラメーター {len(byid)} 個のうち)', flush=True)
    json.dump(out, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
