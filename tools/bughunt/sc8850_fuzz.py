#!/usr/bin/env python3
"""Random MIDI fuzzing of the SC-8850 firmware in the emulator, judged by the firmware's own error
reports (tools/bughunt/sc8850_errwatch.py). Every run boots, sends one random scenario and records the
error kinds it triggered; failing scenarios are written to OUT/fail_<seed>.json for reduction.

    local/venv/bin/python tools/bughunt/sc8850_fuzz.py OUT --runs 600 [--jobs 8] [--families ABCD]
"""
import argparse
import json
import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_errwatch import run_watch  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
PIDS = json.load(open(os.path.join(ROOT, 'local', 'definitions', 'rom_param_ids.json')))
# known: 232 is an alias of 231 (Fine Tune, 40 1x 2A, -1000..1000) the range lookup lacks -> default 0..127
KNOWN_RANGE = {232}
MODES = {'gs': 'f0 41 10 42 12 40 00 7f 00 41 f7', 'gm1': 'f0 7e 7f 09 01 f7', 'gm2': 'f0 7e 7f 09 03 f7',
         'xg': 'f0 43 10 4c 00 00 7e 00 f7', 'gmoff': 'f0 7e 7f 09 02 f7'}


def roland(addr, data):
    body = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f] + data
    return 'f0 41 10 42 12 ' + ' '.join(f'{b:02x}' for b in body) + f' {(-sum(body)) & 0x7f:02x} f7'


def scenario(seed, families):
    r = random.Random(seed)
    fam = families if len(families) > 1 and seed % 2 else r.choice(families)
    ev = ['wait 3200', 'midi ' + MODES[r.choice(list(MODES))], 'wait 16000']
    for _ in range(60 if len(fam) == 1 else 150):
        f = r.choice(fam)
        ch = r.choice([0, 0, 0, 9, r.randrange(16)])
        if f == 'A':
            msb = r.choice([0, r.randrange(128), 120, 121, 126, 127, 64, 65, 8, 16])
            lsb = r.choice([0, 1, 2, 3, 4, r.randrange(128), 117, 118, 119])
            ev += [f'midi {0xb0 | ch:02x} 00 {msb:02x}', f'midi {0xb0 | ch:02x} 20 {lsb:02x}', f'midi {0xc0 | ch:02x} {r.randrange(128):02x}']
            if r.random() < 0.3:
                ev.append('midi ' + MODES[r.choice(list(MODES))])
        elif f == 'B':
            p = r.choice(PIDS)
            a = int(p['address'].lower().replace('x', '%x' % r.randrange(16)), 16)
            if a in (0x7f, 0x40007f):
                continue
            ev.append('midi ' + roland(a, [r.choice([r.randrange(128), 0, 127, 0x40]) for _ in range(p['size'])]))
        elif f == 'C':
            k = r.random()
            if k < 0.4:
                ev += [f'midi {0xb0 | ch:02x} 63 {r.randrange(128):02x}', f'midi {0xb0 | ch:02x} 62 {r.randrange(128):02x}',
                       f'midi {0xb0 | ch:02x} 06 {r.randrange(128):02x}']
            elif k < 0.6:
                ev += [f'midi {0xb0 | ch:02x} 65 00', f'midi {0xb0 | ch:02x} 64 {r.randrange(8):02x}', f'midi {0xb0 | ch:02x} 06 {r.randrange(128):02x}']
            else:
                ev.append(f'midi {0xb0 | ch:02x} {r.randrange(120):02x} {r.randrange(128):02x}')
        else:   # D: XG parameters
            a = [r.choice([0, 2, 8, 0x30, 0x31, 0x10, 3]), r.randrange(32), r.randrange(128)]
            ev.append('midi f0 43 10 4c ' + ' '.join(f'{x:02x}' for x in a) + f' {r.randrange(128):02x} f7')
        ev.append('wait 320')
        if r.random() < 0.2:
            ev += [f'midi {0x90 | ch:02x} {r.randrange(24, 108):02x} 64', 'wait 640', f'midi {0x80 | ch:02x} 3c 00']
    return fam, ev


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--runs', type=int, default=200)
    ap.add_argument('--jobs', type=int, default=8)
    ap.add_argument('--families', default='ABCD')
    ap.add_argument('--seed0', type=int, default=1)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    def one(seed):
        fam, ev = scenario(seed, a.families)
        kinds, s0 = run_watch(ev)
        for k in [k for k in kinds if k[0] == 'range' and int(k[1].split('/')[0]) in KNOWN_RANGE]:
            del kinds[k]
        if kinds or s0:
            json.dump({'seed': seed, 'family': fam, 'kinds': {f'{k[0]}@{k[1]}': v for k, v in kinds.items()}, 'screen0': s0, 'events': ev},
                      open(os.path.join(a.out, f'fail_{seed}.json'), 'w'), indent=0)
        return seed, fam, dict(kinds), s0

    fails = 0
    with ThreadPoolExecutor(a.jobs) as ex:
        for seed, fam, kinds, s0 in ex.map(one, range(a.seed0, a.seed0 + a.runs)):
            if kinds or s0:
                fails += 1
                print(seed, fam, kinds, 'screen0' if s0 else '', flush=True)
    print(f'{a.runs} runs, {fails} with error reports')


if __name__ == '__main__':
    main()
