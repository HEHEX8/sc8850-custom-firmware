#!/usr/bin/env python3
"""Coverage-guided front-panel fuzzing of the SC-8850 firmware in the emulator (bug hunt): random sequences of button
presses, SHIFT combinations, macros into the user instrument / user drum write screens, encoder turns / pushes and previews, after a random MIDI set-up (GS / XG / GM2, drum
parts, user drum sets, EFX), judged by the firmware's own error reports, CPU exceptions and the parameter range scan
(tools/bughunt/sc8850_errwatch.py), with the code trace mapped to the function map: runs that reach functions no run
has reached yet are kept and their tails mutated.

    local/venv/bin/python tools/bughunt/sc8850_panel_fuzz.py OUTDIR [--runs 400] [--jobs 9] [--actions 120] [--seed 1]

OUTDIR gets log.jsonl (one line per run: set-up, new functions, findings), findings/*.txt (the xptrace script of every
run with a finding, replayable with the driver) and coverage.json (functions reached, with the never-executed ones of
local/analysis/funcmap.json marked).
"""
import argparse
import collections
import json
import os
import random
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_errwatch import ALERTS, TEMPLATES, WRITEPC, classify, watch_writes  # noqa: E402

SR = 32000
BTN = {n: i for i, n in enumerate('Edit PartLeft PartRight Drum Variation Instrument Effects Exit Enter Shift Solo '
                                      'Mute Dec Inc F1 F2 F3 F4 InstMap ValuePush PreviewPush'.split())}
NAMES = list(BTN)                                                        # each physical button once
BTN |= {'CursorDown': BTN['Variation'], 'CursorUp': BTN['Instrument']}   # VAR. / INST: on the part screen they move the
# cursor to the VAR. / INST field, in lists VAR. is down and INST is up (manual p.159-166; docs/パネル操作.md)
TOP = ['Edit', 'Effects', 'Drum', 'Instrument', 'InstMap', 'Variation', 'Solo', 'Mute', 'PartLeft', 'PartRight']
GSR = 'f0 41 10 42 12 40 00 7f 00 41 f7'
SETUPS = {
    'none': [],
    'gs': [GSR],
    'xg': ['f0 43 10 4c 00 00 7e 00 f7'],
    'gm2': ['f0 7e 7f 09 03 f7'],
    'gm1': ['f0 7e 7f 09 01 f7'],
    'drum2': [GSR, 'f0 41 10 42 12 40 11 15 02 18 f7'],
    'userdrum': [GSR, 'b9 00 40', 'c9 00'],      # bank 64 on the drum part (not a user drum set)
    'udrumset': [GSR, 'c9 40'],                  # user drum set (program 65)
    'userbank': [GSR, 'b0 00 40', 'c0 00'],
    'efx': [GSR, 'f0 41 10 42 12 40 03 00 01 23 19 f7', 'f0 41 10 42 12 40 41 22 01 5c f7'],
    'notes': [GSR, '90 3c 64', '99 24 64'],
    'mapsel': [GSR, 'b0 00 00', 'b0 20 01', 'c0 10'],
}
MACROS = {                                    # paths random presses practically never find (round 52)
    'uinst': ['Edit', 'F4', 'F4', 'F3'],      # U.INST: Write User Inst? -> Enter writes
    'udrum': ['Drum', 'F2'],                  # Write User Drum?
    'udset': ['Drum', 'F3'],                  # Write User Drum Set?
    'dlist': ['Drum'] + ['CursorDown'] * 18,  # drum edit list down to Assign Group / Rx Note On / Off
    'all': [('PartLeft', 'PartRight')],       # ALL screen (both down at the same instant)
    'editall': [('PartLeft', 'PartRight'), 'Edit'],
    'util': [('Edit', 'PartLeft')],           # UTILITY: SYSTEM / BULK / INIT / DEMO
}


def checksum_fix(h):
    b = bytes.fromhex(h)
    if b[:5] == bytes.fromhex('f041104212') and len(b) > 8:
        body = b[5:-2]
        b = b[:-2] + bytes([(-sum(body)) & 0x7f, 0xf7])
    return 'midi ' + b.hex(' ')


def action(rng):
    r = rng.random()
    if r < 0.04:
        return ('macro', rng.choice(list(MACROS)))
    if r < 0.30:
        return ('press', (rng.choice(NAMES),))
    if r < 0.42:
        return ('press', ('Shift', rng.choice(NAMES)))
    if r < 0.47:
        return ('press', (rng.choice(TOP), rng.choice(['F1', 'F2', 'F3', 'F4'])))
    if r < 0.70:
        return ('enc', rng.choice([1, -1, 1, -1, 3, -3, 10, -10, 50, -50]))
    if r < 0.80:
        return ('press', (rng.choice(['Inc', 'Dec', 'F1', 'F2', 'F3', 'F4']),))
    if r < 0.85:
        return ('hold', (rng.choice(['PreviewPush', 'ValuePush', 'Inc', 'Dec', 'Enter']), rng.choice([0.5, 1.5])))
    if r < 0.93:
        return ('press', (rng.choice(['Enter', 'Exit', 'ValuePush']),))
    return ('wait', rng.choice([0.5, 2.0]))


def lines_for(setup, acts):
    out = ['writes 0', f'wait {int(1.5 * SR)}']
    for m in SETUPS[setup]:
        out += [checksum_fix(m), f'wait {int(0.1 * SR)}']
    out += [f'wait {int(0.5 * SR)}', 'codetrace 1']
    for kind, x in acts:
        if kind == 'press':
            for n in x:
                out += [f'button {BTN[n]} 1', f'wait {int(0.04 * SR)}']
            out.append(f'wait {int(0.06 * SR)}')
            for n in reversed(x):
                out.append(f'button {BTN[n]} 0')
            out.append(f'wait {int(0.15 * SR)}')
        elif kind == 'hold':
            n, t = x
            out += [f'button {BTN[n]} 1', f'wait {int(t * SR)}', f'button {BTN[n]} 0', f'wait {int(0.15 * SR)}']
        elif kind == 'macro':
            for n in MACROS[x]:
                n = n if isinstance(n, tuple) else (n,)
                out += [f'button {BTN[b]} 1' for b in n] + [f'wait {int(0.1 * SR)}'] + [f'button {BTN[b]} 0' for b in reversed(n)]
                out.append(f'wait {int(0.3 * SR)}')
        elif kind == 'enc':
            out += [f'encoder {x}', f'wait {int(0.08 * SR)}']
        else:
            out.append(f'wait {int(x * SR)}')
    out += [f'wait {int(1.0 * SR)}', 'codetrace 0', 'readpc 0 0', 'rangescan 0 400 0 63', 'rangescan 900 930 0 0']
    return out


def run(script):
    tr = tempfile.mktemp()
    env = dict(os.environ, XPTRACE_READPC=f'{ALERTS[0]:x} {TEMPLATES[1]:x}', XPTRACE_WRITEPC=WRITEPC, XPTRACE_EXC='1')
    try:
        p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(script) + '\n', text=True, capture_output=True,
                           env=env, timeout=600)
    except subprocess.TimeoutExpired:
        return set(), collections.Counter({('hang', 'driver timeout'): 1}), False
    code, kinds = set(), collections.Counter()
    if os.path.exists(tr):
        for l in open(tr):
            if l.startswith('C '):
                code.add(int(l.split()[1], 16))
            elif l.startswith('P '):
                _, a, pc, n = l.split()
                k = classify(int(a, 16))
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
    if p.returncode not in (0,):
        kinds[('driver exit', str(p.returncode))] += 1
    return code, kinds, screen0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--runs', type=int, default=400)
    ap.add_argument('--jobs', type=int, default=9)
    ap.add_argument('--actions', type=int, default=120)
    ap.add_argument('--seed', type=int, default=1)
    a = ap.parse_args()
    os.makedirs(os.path.join(a.out, 'findings'), exist_ok=True)
    fm = json.load(open('local/analysis/funcmap.json'))['functions']
    spans = sorted((int(f['addr'], 16), int(f['end'], 16), f['addr'], f.get('executedFraction', 0) == 0) for f in fm)
    starts = [s[0] for s in spans]
    import bisect

    def func_of(addr):
        i = bisect.bisect_right(starts, addr) - 1
        if i >= 0 and spans[i][0] <= addr <= spans[i][1]:
            return spans[i][2]
        return None
    never = {s[2] for s in spans if s[3]}
    base_code, base_kinds, _ = run(lines_for('none', []))       # what a run with no actions reports anyway
    base_k = set(base_kinds)
    seen = {func_of(x) for x in base_code} - {None}
    rng = random.Random(a.seed)
    corpus = []                                                  # (setup, actions) that reached new functions
    log = open(os.path.join(a.out, 'log.jsonl'), 'w')
    batch_no = 0
    done = 0
    while done < a.runs:
        batch = []
        for _ in range(min(a.jobs, a.runs - done)):
            if corpus and rng.random() < 0.6:
                setup, acts = rng.choice(corpus)
                cut = rng.randrange(len(acts) + 1)
                acts = acts[:cut] + [action(rng) for _ in range(max(10, a.actions - cut))]
            else:
                setup = rng.choice(list(SETUPS))
                acts = [action(rng) for _ in range(a.actions)]
            batch.append((setup, acts))
        with ThreadPoolExecutor(a.jobs) as ex:
            results = list(ex.map(lambda sa: run(lines_for(*sa)), batch))
        for (setup, acts), (code, kinds, screen0) in zip(batch, results):
            done += 1
            funcs = {func_of(x) for x in code} - {None}
            new = funcs - seen
            seen |= funcs
            agg = collections.defaultdict(lambda: [0, set()])
            for k, n in kinds.items():
                if k in base_k or k[0] == 'alert':     # 'alert' = the alert table's header, read for every ordinary popup
                    continue
                key = f'{k[0]}: {k[1]}' if k[0] in ('range', 'exception', 'hang', 'driver exit', 'popup') else k[0]
                agg[key][0] += n
                agg[key][1].add(k[1])
            findings = {key: (v[0] if key.startswith(('range', 'exception', 'hang', 'driver', 'popup')) else f'{v[0]} reads by {",".join(sorted(v[1])[:4])}')
                        for key, v in agg.items()}
            if screen0:
                findings['screen 0 (DEBUG MAIN) requested'] = 1
            if new:
                corpus.append((setup, acts))
            rec = {'run': done, 'setup': setup, 'new': len(new), 'newNever': sorted(new & never), 'findings': findings}
            log.write(json.dumps(rec) + '\n')
            log.flush()
            if findings:
                path = os.path.join(a.out, 'findings', f'run{done:04d}.txt')
                open(path, 'w').write('\n'.join(lines_for(setup, acts)) + '\n')
                print(f'run {done} [{setup}] FINDINGS {findings}', flush=True)
        batch_no += 1
        reached_never = len(seen & never)
        print(f'{done} runs, functions reached {len(seen)}, of the never-executed {reached_never}/{len(never)}, corpus {len(corpus)}',
              flush=True)
    json.dump({'reached': sorted(seen), 'neverReached': sorted(seen & never)}, open(os.path.join(a.out, 'coverage.json'), 'w'), indent=1)


if __name__ == '__main__':
    main()
