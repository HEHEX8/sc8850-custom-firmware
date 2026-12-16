#!/usr/bin/env python3
"""Insertion-effect (EFX) types and their parameters from the SC-8850 owner's manual (your
own copy), as text from `pdftotext -layout`: type number, the two bytes sent to 40 03 00,
and for each parameter its number, address (40 03 xx) and value range. Only these facts are
kept; the manual's descriptions are not.

    pdftotext -layout SC-8850_UserManual.pdf manual.txt
    local/venv/bin/python tools/rom/extract_sc8850_efx.py manual.txt -o local/definitions/sc8850_efx.json
"""
import argparse
import json
import re
import unicodedata

TYPE = re.compile(r'(\d{2})：\s*([^（\[]+?)\s*（([^）]*)）\s*(?:\[\s*([0-9A-F]{2})H,\s*([0-9A-F]{2})H\s*\])?')
TYPE_BYTES = re.compile(r'^\s*\[\s*([0-9A-F]{2})H,\s*([0-9A-F]{2})H\s*\]')
PARAM = re.compile(r'^\s*([＋+＃#*]?)\s*([A-Za-z0-9][^（\[]*?)\s*(?:（([^）]*)）)?\s*(.*?)\s*\[\s*(\d+)\s*\(\s*40 03 ([0-9A-F]{2})\s*\)\s*\]')


def width(s):
    return sum(2 if unicodedata.east_asian_width(c) in 'WF' else 1 for c in s)


def columns(page):
    """The page's text as its left column, then its right column (split where segments start
    right of the middle, by display width)."""
    left, right = [], []
    for line in page.split('\n'):
        l, r = [], []
        pos = 0
        for m in re.finditer(r'\S+(?: {1,5}\S+)*', line):
            seg = m.group(0)
            start = width(line[:m.start()])
            (r if start >= 70 else l).append(seg)
        left.append(' '.join(l))
        right.append(' '.join(r))
    return left + right


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('text')
    ap.add_argument('-o', '--output', required=True)
    a = ap.parse_args()
    pages = open(a.text, encoding='utf-8').read().split('\f')
    types, cur, pending = [], None, None
    for page in pages:
        if '40 03' not in page and 'H, ' not in page:
            continue
        for line in columns(page):
            m = TYPE.search(line)
            if m and ('[' in line or pending is None):
                cur = {'number': int(m.group(1)), 'name': m.group(2).strip(), 'nameJa': m.group(3).strip(),
                       'bytes': [m.group(4), m.group(5)] if m.group(4) else None, 'params': []}
                types.append(cur)
                continue
            if cur and cur['bytes'] is None:
                b = TYPE_BYTES.search(line)
                if b:
                    cur['bytes'] = [b.group(1), b.group(2)]
                    continue
            p = PARAM.search(line)
            if p and cur:
                cur['params'].append({'number': int(p.group(5)), 'address': '4003' + p.group(6),
                                      'name': p.group(2).strip(), 'nameJa': (p.group(3) or '').strip(),
                                      'range': p.group(4).strip(),
                                      'mark': {'＋': 'controlled by EFX CONTROL', '+': 'controlled by EFX CONTROL',
                                               '＃': 'output', '#': 'output'}.get(p.group(1), None)})
    # keep one entry per type number (the list section; earlier examples in the text repeat names)
    by = {}
    for t in types:
        if t['bytes'] and (t['number'] not in by or len(t['params']) > len(by[t['number']]['params'])):
            by[t['number']] = t
    out = [by[k] for k in sorted(by)]
    for t in out:
        seen, ps = set(), []
        for p in t['params']:
            if p['address'] not in seen:
                seen.add(p['address'])
                ps.append(p)
        t['params'] = sorted(ps, key=lambda p: p['address'])
        t['type'] = ''.join(t.pop('bytes'))
    json.dump(out, open(a.output, 'w'), ensure_ascii=False, indent=1)
    print(f'{len(out)} EFX types, {sum(len(t["params"]) for t in out)} parameters')


if __name__ == '__main__':
    main()
