#!/usr/bin/env python3
"""ユーザー設定 (User Settings) の書いて戻す検査 (バグ探し / bug hunt): 説明書 (p.137-138) によると、EDIT ALL の画面の WRITE は、
ユーザーの楽器 / ドラムとシステム (ユーティリティー) のパラメーターを除く、音のパラメーターをすべて保存し、LOAD (または
Startup = User での電源投入) でそれを戻す。パラメーター ID の表の 1 バイトのパラメーターをすべて電源投入時の値から動かし
(tools/bughunt/sc8850_reset_check.py と同じように)、パネルからユーザー設定を書き、ファーム自身の読み出し関数 (getter)
の値 (rangescan all、パート 0〜15) を 4 つの実行で比べる:
  changed        変えた直後
  reset          WRITE、GS リセット                       (対照: リセットだけで戻るもの)
  load           WRITE、GS リセット、LOAD (SHIFT + DRUM、ENTER)
  boot           WRITE、UTIL SYSTEM で Startup = User を保存、再起動
'load' / 'boot' の後の値が 'changed' と違うパラメーターを報告する。

    local/venv/bin/python tools/bughunt/sc8850_usersettings_check.py OUT.json
"""
import argparse
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_reset_check import RESETS, SCAN, change_lines, scan  # noqa: E402
from sc8850_ui import BTN, SR  # noqa: E402


def press(*names, hold=0.1, after=0.4):
    """ボタンを同じ時刻に押し (ALL / UTIL にはそれが要る)、逆の順で離す。"""
    return [f'button {BTN[n]} 1' for n in names] + [f'wait {int(hold * SR)}'] + \
           [f'button {BTN[n]} 0' for n in reversed(names)] + [f'wait {int(after * SR)}']


WRITE = press('Edit') + press('PartLeft', 'PartRight') + press('F2') + press('Enter') + ['wait 96000'] + press('Exit') + press('Exit')
LOAD = press('Shift', 'Drum') + press('Enter') + ['wait 96000'] + press('Exit')
STARTUP_USER = press('Edit', 'PartLeft') + press('F1') + press('Variation') * 4 + press('Inc') + press('Enter') + ['wait 64000'] + press('Exit')
GSR = 'midi ' + RESETS['GS reset']


def run_scan(lines):
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'], input='\n'.join(['writes 0', 'wait 48000'] + lines + ['wait 32000'] + SCAN) + '\n',
                       text=True, capture_output=True, timeout=1800)
    out = {}
    for l in p.stdout.splitlines():
        if l.startswith('R '):
            f = l.split()
            out[(int(f[1]), int(f[2]))] = int(f[3])
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    a = ap.parse_args()
    ids = json.load(open('local/definitions/rom_param_ids.json'))
    names = {e['id']: e['address'] for e in ids}
    power = scan([])
    change = change_lines(ids, power) + ['wait 3200']
    runs = {'changed': change, 'reset': change + WRITE + [GSR, 'wait 9600'],
            'load': change + WRITE + [GSR, 'wait 9600'] + LOAD,
            'boot': change + WRITE + STARTUP_USER + ['reboot', 'wait 160000']}
    with ThreadPoolExecutor(4) as ex:
        res = dict(zip(runs, ex.map(run_scan, runs.values())))
    base = res['changed']
    pw = {k: v[0] for k, v in power.items()}
    moved = {k for k in base if pw.get(k) != base[k]}
    out = {'moved': len(moved)}
    for r in ('reset', 'load', 'boot'):
        diff = sorted((k, base[k], res[r].get(k)) for k in base if res[r].get(k) != base[k])
        byid = {}
        for (pid, sub), x, y in diff:
            byid.setdefault(pid, []).append(f'{sub}: {x}->{y}' + (' (電源投入時の値)' if y == pw.get((pid, sub)) else ''))
        out[r] = {str(pid): {'address': names.get(pid, '?'), 'parts': v} for pid, v in byid.items()}
        print(f'{r}: 変えた状態と違うパラメーター {len(byid)} 個 (値 {len(diff)} 個)', flush=True)
    json.dump(out, open(a.out, 'w'), indent=1)


if __name__ == '__main__':
    main()
