#!/usr/bin/env python3
"""パラメーターの副作用を調べる (バグ探し。バグ #17 の類)。ファームのパラメーター ID の表 (local/definitions/rom_param_ids.json) の
1 バイトの SysEx のパラメーターのそれぞれについて、今の値から 1 つ離れた値を送り、パート 0-15 のすべてのパラメーターの値を
ファーム自身の読み出しの処理 (getter) で読み戻す (xptrace 'rangescan ... all': 0x296d52 が値、0x297ce4 が範囲)。
値が変わったほかのパラメーターを報告する。--resend では各パラメーターに今の値を送り (変化なし)、送り直しで副作用を
起こす処理を捕まえる (#17: Use For Rhythm Part = OFF が Assign Mode を戻してしまう)。予想どおりの依存 (マクロ、
モード、リセット) も出るので、手で仕分ける。

    local/venv/bin/python tools/bughunt/sc8850_clobber_check.py OUT.json [--jobs 9] [--only 230,231]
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

SCAN = ['rangescan 0 400 0 15 all', 'rangescan 900 930 0 0 all']
SKIP_ADDR = {'00007F', '40007F', '400004', '400005', '400006', '400000'}   # モードの設定、GS リセット、マスターのチューン・ボリューム ...


def gs(addr, v):
    b = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f, v]
    model = 0x42
    return 'midi ' + bytes([0xF0, 0x41, 0x10, model, 0x12] + b + [(-sum(b)) & 0x7f, 0xF7]).hex(' ')


def scan(extra):
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, '/dev/null'], input='\n'.join(['writes 0', 'wait 48000'] + extra +
                                                                              ['wait 9600'] + SCAN) + '\n',
                       text=True, capture_output=True, timeout=600)
    out = {}
    for l in p.stdout.splitlines():
        if l.startswith('R '):
            f = l.split()
            out[(int(f[1]), int(f[2]))] = (int(f[3]), int(f[4]), int(f[5]))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--only')
    ap.add_argument('--resend', action='store_true', help='代わりに各パラメーターへ今の値を送る (変化なし)')
    ap.add_argument('--prefix-alt', action='store_true', help='先にパート 0 のパラメーターをすべて既定から動かしておく (#17 が出るのに要る状態)')
    a = ap.parse_args()
    ids = json.load(open('local/definitions/rom_param_ids.json'))
    prefix = []
    if a.prefix_alt:
        b0 = scan([])
        for e in ids:
            c = b0.get((e['id'], 0))
            if e['size'] == 1 and e['address'] not in SKIP_ADDR and e['scope'] == 2 and c and c[1] != c[2]:
                v, lo, hi = c
                alt = lo + (v - lo + max(1, (hi - lo + 1) // 3)) % (hi - lo + 1)
                if e['address'].endswith('15'):      # Use For Rhythm Part: パートは普通のパートのままにする
                    continue
                prefix.append(gs(int(e['address'], 16), alt))
    base = scan(prefix)
    todo = []
    for e in ids:
        if e['size'] != 1 or e['address'] in SKIP_ADDR:
            continue
        if a.only and str(e['id']) not in a.only.split(','):
            continue
        cur = base.get((e['id'], 0))
        if not cur:
            continue
        v, lo, hi = cur
        if lo == hi and not a.resend:
            continue
        new = v if a.resend else (hi if v != hi else lo)
        todo.append((e, new))

    def job(t):
        e, new = t
        after = scan(prefix + [gs(int(e['address'], 16), max(0, min(127, new)))])
        changed = sorted((k, base[k][0], after[k][0]) for k in base if k in after and after[k][0] != base[k][0])
        own = [c for c in changed if c[0][0] == e['id']]
        other = [c for c in changed if c[0][0] != e['id']]
        return e, new, own, other
    res = []
    with ThreadPoolExecutor(a.jobs) as ex:
        for e, new, own, other in ex.map(job, todo):
            r = {'id': e['id'], 'address': e['address'], 'scope': e['scope'], 'sent': new,
                 'ownChanged': [f'{k[0]}/{k[1]} {x}->{y}' for k, x, y in own][:4],
                 'others': [f'{k[0]}/{k[1]} {x}->{y}' for k, x, y in other]}
            res.append(r)
            if other:
                print(f"pid {e['id']} ({e['address']}) = {new}: own {r['ownChanged'][:2]}  others {len(other)}: {r['others'][:6]}", flush=True)
    json.dump(res, open(a.out, 'w'), indent=1)
    print(f'送ったパラメーター {len(res)} 個、ほかのパラメーターを変えたもの {sum(1 for r in res if r["others"])} 個')


if __name__ == '__main__':
    main()
