#!/usr/bin/env python3
"""tools/README.md の目次に載っていない道具を、各道具の頭の説明 (docstring か最初のコメント) の 1 行目から足す (2026-12-19)。

すでに載っている行は書き換えない。分類 (## common/ など) の表に差し込み、表ごとに名前の順に並べ直す。
消えた道具の行は消さずに一覧で知らせる。

    local/venv/bin/python tools/common/tools_index.py          (足す)
    local/venv/bin/python tools/common/tools_index.py --check  (足すものと消えたものを出すだけ)
"""
import ast
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
README = os.path.join(ROOT, 'tools', 'README.md')
EXT = ('.py', '.c', '.swift', '.sh')


def summary(path):
    """道具の頭の説明の 1 行目 (表に入れるので | は / に)"""
    text = open(path, encoding='utf-8', errors='replace').read()
    line = ''
    if path.endswith('.py'):
        try:
            doc = ast.get_docstring(ast.parse(text)) or ''
        except SyntaxError:
            doc = ''
        line = doc.strip().splitlines()[0] if doc.strip() else ''
    if not line:
        for l in text.splitlines()[:15]:
            s = l.strip().lstrip('#/*').strip()
            if s and not s.startswith('!') and 'coding' not in s:
                line = s
                break
    return line.replace('|', '/')


def tracked():
    out = subprocess.run(['git', 'ls-files', 'tools'], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    for f in out.split():
        parts = f.split('/')
        if len(parts) >= 3 and f.endswith(EXT) and not parts[-1].startswith('_') and parts[-1] != 'toolpath.py':
            yield parts[1], '/'.join(parts[2:]), f


def main():
    check = '--check' in sys.argv
    lines = open(README, encoding='utf-8').read().split('\n')
    listed = {m.group(1) for l in lines for m in [re.match(r'\| `([^`]+)` \|', l)] if m}
    sec, rows = None, {}                          # 分類 → [(表の行の番号, 名前)]
    for i, l in enumerate(lines):
        m = re.match(r'## (\w+)/', l)
        if m:
            sec = m.group(1)
            continue
        m = re.match(r'\| `([^`]+)` \|', l)
        if m and sec:
            rows.setdefault(sec, []).append((i, m.group(1)))
    add = {}
    have = set()
    for cat, name, path in tracked():
        have.add(name)
        if name in listed:
            continue
        if cat not in rows:
            print(f'分類の表がない: {path}')
            continue
        add.setdefault(cat, []).append((name, summary(os.path.join(ROOT, path))))
    gone = sorted(n for n in listed if n not in have and n.endswith(EXT))
    for cat, items in add.items():
        for name, s in items:
            print(f'足す: {cat}/{name}  {s[:80]}')
    for n in gone:
        print(f'目次にあるが見つからない: {n}')
    if check:
        return
    # 後ろの行から差し込む (番号がずれないように)
    inserts = []
    for cat, items in add.items():
        for name, s in items:
            r = rows[cat]
            after = [i for i, n in r if n.lower() < name.lower()]
            pos = (max(after) if after else r[0][0] - 1) + 1
            inserts.append((pos, f'| `{name}` | {s} |'))
    inserts.sort(key=lambda x: x[1].lower(), reverse=True)      # 同じ位置に入るものは名前の逆順に差し込むと、名前の順に並ぶ
    inserts.sort(key=lambda x: -x[0])
    for pos, text in inserts:
        lines.insert(pos, text)
    lines = sort_tables(lines)
    open(README, 'w', encoding='utf-8').write('\n'.join(lines))
    print(f'{len(inserts)} 本を足した (表は名前の順に並べ直した)')


def sort_tables(lines):
    """続いている道具の行 (| `名前` |) の塊を、名前の順に並べ直す"""
    out, block = [], []
    key = lambda l: re.match(r'\| `([^`]+)`', l).group(1).lower()
    for l in lines + ['']:
        if re.match(r'\| `[^`]+` \|', l):
            block.append(l)
            continue
        out += sorted(block, key=key)
        block = []
        out.append(l)
    return out[:-1]


if __name__ == '__main__':
    main()
