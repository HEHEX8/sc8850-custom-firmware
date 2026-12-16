#!/usr/bin/env python3
"""drive.py で記録した端末の画面 (ANSI の色と \r の上書きつき) を、見たままの HTML に描き直す。

    python3 local/analysis/dist_ui/ansi_html.py 記録.log 出力.html"""
import html, re, sys

raw = open(sys.argv[1], 'rb').read().decode('utf-8', 'ignore'); raw = re.sub(r'\r+\n', '\n', raw)
FG = {30: '#000', 31: '#c33', 32: '#3a3', 33: '#c90', 34: '#36c', 35: '#b3b', 36: '#2aa', 37: '#ccc',
      90: '#888', 91: '#f66', 92: '#6d6', 93: '#fd5', 94: '#69f', 95: '#e6e', 96: '#5dd', 97: '#fff'}
BG = {40: '#000', 41: '#c33', 42: '#3a3', 43: '#c90', 44: '#36c', 45: '#b3b', 46: '#2aa', 47: '#ccc', 100: '#666'}
lines, cur, style = [], [], {}
for tok in re.split(r'(\x1b\[[0-9;]*[mK]|\r|\n)', raw):
    if not tok:
        continue
    if tok == '\n':
        lines.append(cur); cur = []
    elif tok == '\r':
        cur = []                                  # 同じ行の上書き: 頭から描き直す
    elif tok.endswith('K'):
        pass
    elif tok.startswith('\x1b['):
        for c in [int(x or 0) for x in tok[2:-1].split(';')]:
            if c == 0: style = {}
            elif c == 1: style['b'] = 1
            elif c == 2: style['fg'] = '#888'
            elif c in FG: style['fg'] = FG[c]
            elif c in BG: style['bg'] = BG[c]
            elif c == 49: style.pop('bg', None)
    else:
        cur.append((tok, dict(style)))
lines.append(cur)
out = []
for ln in lines:
    row = ''
    for t, st in ln:
        css = ''.join([f'color:{st["fg"]};' if 'fg' in st else '', f'background:{st["bg"]};' if 'bg' in st else '',
                       'font-weight:bold;' if 'b' in st else ''])
        row += f'<span style="{css}">{html.escape(t)}</span>' if css else html.escape(t)
    out.append(row)
text = '\n'.join(out)
text = re.sub(r'\n{3,}', '\n\n', text)
open(sys.argv[2], 'w').write('<!DOCTYPE html><meta charset="utf-8"><title>端末の画面</title>'
                             '<body style="background:#1e1e1e;margin:0"><pre style="color:#ddd;font:14px/1.45 Menlo,monospace;padding:16px">'
                             + text + '</pre>')
