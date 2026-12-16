#!/usr/bin/env python3
"""Who reads a ROM / RAM range: runs the coverage workloads (tools/firmware/sc8850_coverage_work.py) with
xptrace XPTRACE_READPC on the bus range and reports, per reading instruction, the addresses it
read, with the function it belongs to (local/analysis/funcmap.json) and the workloads that hit it.

    local/venv/bin/python tools/firmware/sc8850_readers.py LO HI [--jobs effects,params,...] [--json OUT]

LO / HI are bus addresses (hex): program ROM 0x200000-0x2fffff, data ROM 0xd00000-0xefffff,
internal ROM 0x0-0xffff, RAM 0x1000000-0x107ffff.
"""
import argparse
import collections
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..'))
import toolpath  # noqa: E402,F401
os.chdir(os.path.join(HERE, '..', '..'))
_argv, sys.argv = sys.argv, [sys.argv[0], tempfile.mkdtemp()]
import sc8850_coverage_work as W  # noqa: E402  (reads sys.argv[1] at import)
import xp_probe as X  # noqa: E402
sys.argv = _argv

JOBS = {'tones1': lambda: W.tones('1'), 'tones4': lambda: W.tones('4'), 'allsel': W.allsel, 'drums12': lambda: W.drums(['1', '2']),
        'effects': W.effects, 'params': W.params, 'controllers': W.controllers, 'modes': W.modes, 'idle': W.base, 'panel': W.panel}


def run(name, lo, hi):
    s = JOBS[name]()
    tr = tempfile.mktemp()
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(s.lines + ['readpc 0 0']) + '\n', text=True, capture_output=True,
                   env=dict(os.environ, XPTRACE_READPC=f'{lo:x} {hi:x}'))
    out = []
    if os.path.exists(tr):
        out = [l.split()[1:] for l in open(tr) if l.startswith('P ')]
        os.remove(tr)
    return name, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('lo')
    ap.add_argument('hi')
    ap.add_argument('--jobs', default=','.join(JOBS))
    ap.add_argument('--json')
    a = ap.parse_args()
    lo, hi = int(a.lo, 16), int(a.hi, 16)
    funcs = json.load(open('local/analysis/funcmap.json'))['functions']
    spans = sorted((int(f['addr'], 16), int(f['end'], 16), f['addr']) for f in funcs)

    def owner(pc):
        best = None
        for s, e, n in spans:
            if s <= pc <= e and (best is None or s > best[0]):
                best = (s, n)
        return best[1] if best else '?'

    addrs, counts, jobs = collections.defaultdict(set), collections.Counter(), collections.defaultdict(set)
    names = a.jobs.split(',')
    with ThreadPoolExecutor(min(len(names), 9)) as ex:
        for job, out in ex.map(lambda n: run(n, lo, hi), names):
            for ad, pc, n in out:
                addrs[pc].add(int(ad, 16))
                counts[pc] += int(n)
                jobs[pc].add(job)
    rows = []
    for pc, s in addrs.items():
        rows.append({'pc': pc, 'func': owner(int(pc, 16)), 'lo': '%x' % min(s), 'hi': '%x' % max(s), 'addrs': len(s), 'reads': counts[pc],
                     'jobs': sorted(jobs[pc])})
    rows.sort(key=lambda r: int(r['lo'], 16))
    for r in rows:
        print(f"{r['lo']}-{r['hi']}  {r['addrs']:6d} addrs {r['reads']:8d} reads  pc {r['pc']:>6} in {r['func']:>6}  {','.join(r['jobs'])}")
    allread = set().union(*addrs.values()) if addrs else set()
    print(f'{len(allread)} of {hi - lo} bytes read')
    if a.json:
        json.dump(rows, open(a.json, 'w'), indent=1)


if __name__ == '__main__':
    main()
