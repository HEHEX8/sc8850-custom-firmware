#!/usr/bin/env python3
"""Which bytes of the SERV work areas (0x1004b78, 248 B; 0x1004c7a, 68 B) the internal-ROM voice code reads
or writes, over the coverage workloads of tools/firmware/sc8850_coverage_work.py plus the demo songs. Accesses by
the state copies themselves (0x780-0x877) and by the boot RAM clear (0x220c4e) are left out.

    local/venv/bin/python tools/firmware/sc8850_workarea.py OUT_DIR [job ...]   -> OUT_DIR/workarea.json
"""
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
OUT = sys.argv[1]
sys.argv = [sys.argv[0], OUT] + sys.argv[2:]
import sc8850_coverage_work as C  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import xp_probe as X  # noqa: E402

LO, HI = 0x1004b78, 0x1004c7a + 68
IGNORE = lambda pc: 0x780 <= pc < 0x878 or pc == 0x220c4e or 0x2b4000 <= pc < 0x2e0000


def run(job):
    name, lines = job
    tr = os.path.join(OUT, name + '.wa')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(lines + ['readpc 0 0', 'writeagg']) + '\n', text=True,
                   capture_output=True, env=dict(os.environ, XPTRACE_WRITEPC=f'{LO:x} {HI:x}', XPTRACE_WRITEAGG='1',
                                                 XPTRACE_READPC=f'{LO:x} {HI:x}'))
    rd, wr = {}, {}
    for line in open(tr):
        p = line.split()
        if p and p[0] in ('P', 'WA'):
            a, pc = int(p[1], 16), int(p[2], 16)
            if IGNORE(pc) or not LO <= a < HI:
                continue
            (rd if p[0] == 'P' else wr).setdefault(a, set()).add(pc)
    os.remove(tr)
    return name, rd, wr


def jobs(names):
    smf = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'local', 'rom', 'unpacked', 'smf')
    out = []
    builders = {'tones1': lambda: C.tones('1'), 'tones2': lambda: C.tones('2'), 'tones3': lambda: C.tones('3'),
                'tones4': lambda: C.tones('4'), 'allsel': C.allsel, 'drums12': lambda: C.drums(['1', '2']),
                'drums34': lambda: C.drums(['3', '4']), 'params': C.params, 'controllers': C.controllers, 'modes': C.modes}
    for n in names:
        if n in builders:
            out.append((n, builders[n]().lines))
        elif n.startswith('smf'):
            f = sorted(os.listdir(smf))[int(n[3:])]
            out.append((n, ['writes 0'] + S.script(os.path.join(smf, f), tail=0.5).lines[1:]))
    return out


if __name__ == '__main__':
    names = sys.argv[2:] or ['tones1', 'tones2', 'tones3', 'tones4', 'allsel', 'drums12', 'drums34', 'params', 'controllers',
                             'modes'] + [f'smf{i}' for i in range(42)]
    path = os.path.join(OUT, 'workarea.json')
    agg = json.load(open(path)) if os.path.exists(path) else {'read': {}, 'write': {}, 'jobs': []}
    with ThreadPoolExecutor(9) as ex:
        for name, rd, wr in ex.map(run, jobs(names)):
            for k, src in (('read', rd), ('write', wr)):
                for a, pcs in src.items():
                    agg[k].setdefault(f'{a:x}', [])
                    agg[k][f'{a:x}'] = sorted(set(agg[k][f'{a:x}']) | {f'{p:x}' for p in pcs})
            agg['jobs'].append(name)
            t248 = {int(a, 16) - 0x1004b78 for k in ('read', 'write') for a in agg[k] if int(a, 16) < 0x1004b78 + 248}
            t68 = {int(a, 16) - 0x1004c7a for k in ('read', 'write') for a in agg[k] if int(a, 16) >= 0x1004c7a}
            print(f'{name:12s} touched so far: 248 B area {len(t248)}, 68 B area {len(t68)}', flush=True)
            json.dump(agg, open(path, 'w'))
