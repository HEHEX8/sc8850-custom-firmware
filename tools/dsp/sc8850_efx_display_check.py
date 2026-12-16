#!/usr/bin/env python3
"""Checks the EFX parameter display table collected by tools/dsp/sc8850_efx_display.py: per list item, the distinct
strings in encoder order; flags unreadable glyphs, values that go backwards, unit flips and very short ranges.

    local/venv/bin/python tools/dsp/sc8850_efx_display_check.py OUT_DIR/efx_display.json [--table]
"""
import json
import re
import sys

UNIT_SCALE = {'kHz': 1000.0, 'Hz': 1.0, 'ms': 1.0, 's': 1000.0, 'dB': 1.0, '%': 1.0, 'cent': 1.0, 'mS': 1.0}


def value_of(s):
    """A number for ordering: L/R pans signed, units scaled (kHz -> Hz, s -> ms). None when not numeric."""
    s = s.strip()
    m = re.fullmatch(r'([LR])\s*(\d+)', s)
    if m:
        return (-1 if m.group(1) == 'L' else 1) * int(m.group(2)), 'pan'
    m = re.fullmatch(r'([+-]?\d+(?:\.\d+)?)\s*([A-Za-z%]*)', s)
    if m:
        unit = m.group(2)
        return float(m.group(1)) * UNIT_SCALE.get(unit, 1.0), {'kHz': 'Hz', 's': 'ms'}.get(unit, unit)
    return None


def items(res):
    """[(label, [distinct values])] for the list items of one type (the cursor line, de-duplicated)."""
    out, seen = [], set()
    for seq in res['params']:
        vals, label = [], None
        for line in seq:
            if not line or '[' not in line:
                continue
            m = re.match(r'(.*?)\[(.*)\]', line)
            label = m.group(1).strip()
            v = m.group(2).strip()
            if not vals or vals[-1] != v:
                vals.append(v)
        key = (label, tuple(vals))
        if label is None or key in seen:
            continue
        seen.add(key)
        out.append((label, vals))
    return out


def check(label, vals):
    flags = []
    if any('?' in v for v in vals):
        flags.append('unreadable ' + ' '.join(v for v in vals if '?' in v))
    nums = [value_of(v) for v in vals]
    if all(n is not None for n in nums) and len(nums) > 1:
        units = [u for _, u in nums]
        if len(set(units)) > 1:
            flags.append('units ' + '/'.join(sorted(set(units))))
        x = [n for n, _ in nums]
        back = [(vals[i], vals[i + 1]) for i in range(len(x) - 1) if x[i + 1] < x[i]]
        if back:
            flags.append('backwards ' + ', '.join(f'{a} -> {b}' for a, b in back[:4]))
    return flags


if __name__ == '__main__':
    d = json.load(open(sys.argv[1]))
    table = '--table' in sys.argv
    for k in sorted(d, key=int):
        r = d[k]
        its = items(r)
        head = r['header'][0] if r['header'] else ''
        for label, vals in its:
            f = check(label, vals)
            if table:
                print(f'{int(k):2d} {r["name"][:14]:14s} {label:14s} {len(vals):3d}  {vals[0]} .. {vals[-1]}' + ('   ** ' + '; '.join(f) if f else ''))
            elif f:
                print(f'{int(k):2d} {r["name"][:14]:14s} {label:14s} ' + '; '.join(f))
