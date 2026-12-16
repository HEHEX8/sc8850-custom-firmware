#!/usr/bin/env python3
"""Decide per EFX program whether the lsp_blockfix result is kept: run each EFX type that uses the program
from the emulator's real post-load state (tools/dsp/lsp_realstate.py) with and without the fix; keep the fix
only when the idle output, as the XP gets it (>> 8), does not move more than the original's (a constant
DC is taken by the XP1 junction, a moving one is not). Writes local/builds/lsp_validation.json.

    local/venv/bin/python tools/dsp/lsp_validate.py
"""
import json
import os
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import lsp_blockfix as B  # noqa: E402
from lsp_realstate import capture, run  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def job(item):
    """The largest number of fixed blockers (in patch3's order) whose idle output does not move more than the
    stock's: a fixed program may not wobble at idle where the stock sits at a constant DC (the XP's DC cut then
    gives exact zero; a wobble of one XP unit would toggle the output). Returns (n, name, {'keep_fix', 'limit',
    'types'}) or (n, name, None) when the program has no fix."""
    n, name, w, types = item
    params = B.protected(n)
    new, used, _ = B.patch3(w, params)
    if new is None or not used:
        return n, name, None
    caps = {}
    for t in types:
        caps[t] = capture(int(t, 16))
    xp = lambda v: (v[1] >> 8) - (v[0] >> 8)
    res = []
    for limit in range(len(used), 0, -1):
        new, used_l, _ = B.patch3(w, params, limit=limit)
        if new is None or len(used_l) != limit:
            continue
        res = []
        for t in types:
            live, ring, accs, io = caps[t]
            oa = run(live, ring, accs, io, w, w, both=True)[-16000:]
            ob = run(live, ring, accs, io, w, new, both=True)[-16000:]
            res.append({'type': t, 'orig': [int(oa.min()), int(oa.max())], 'fixed': [int(ob.min()), int(ob.max())]})
        if all(xp(r['fixed']) <= xp(r['orig']) for r in res):
            return n, name, {'keep_fix': True, 'limit': limit, 'types': res}
    return n, name, {'keep_fix': False, 'limit': 0, 'types': res}


def main():
    idx = json.load(open(os.path.join(B.LSPDIR, 'index.json')))['programs']
    types = {p['program']: [u['type'] for u in p['usedBy']] for p in idx}
    items = [(n, name, w, types.get(n, [])) for n, name, w in B.programs() if types.get(n)]
    out = {}
    with ThreadPoolExecutor(10) as ex:
        for n, name, r in ex.map(job, items):
            if r is None:
                continue
            out[str(n)] = dict(name=name, **r)
            print(n, name, f"keep {r['limit']}" if r['keep_fix'] else 'DROP', r['types'], flush=True)
    json.dump(out, open(os.path.join(ROOT, 'local', 'builds', 'lsp_validation.json'), 'w'), indent=1)


if __name__ == '__main__':
    main()
