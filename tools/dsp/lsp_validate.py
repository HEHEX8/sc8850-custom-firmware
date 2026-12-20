#!/usr/bin/env python3
"""EFX のプログラムごとに、lsp_blockfix の結果を残すかを決める。そのプログラムを使う EFX タイプをそれぞれ、エミュの
読み込み後の本物の状態 (tools/dsp/lsp_realstate.py) から、直しありとなしで走らせる。無音時の出力が、XP の受け取る形 (>> 8) で
元より大きく動かないときだけ直しを残す (一定の DC は XP1 のつなぎ目で取れるが、動く DC は取れない)。local/builds/lsp_validation.json に書く。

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
    """無音時の出力が純正より大きく動かない範囲で、直す妨げ (blocker) の数の最大 (patch3 の順で)。純正が一定の DC に
    留まる所で、直したプログラムが無音時に揺れてはいけない (XP の DC カットでちょうど 0 になる所が、XP の 1 単位の揺れで
    出力が切り替わってしまう)。(n, name, {'keep_fix', 'limit', 'types'}) を返す。プログラムに直しがなければ
    (n, name, None)。"""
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
