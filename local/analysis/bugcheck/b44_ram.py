#!/usr/bin/env python3
"""#44: XG のドラムの拡張表 (0x1010c00〜0x1012c00) と、XG の文字表示 (xgdisp) / ドラムの NRPN (xgnrpn) の作業 RAM の重なりを、エミュの RAM で確かめる (2026-12-16)。
XG On のあと、表のセットアップ 5 (0x1012000〜) が 0x40 で埋まっているかを見て、XG の文字表示 (06 00 00 "HELLO SC-8850") と、ドラムの NRPN (Cutoff、
14 rr) を送ったあと、表の中が書き換わるか、を出す。xgdisp / xgnrpn の作業 RAM の新しい場所 (Build 0155 から 0x1007000 / 0x1007200) も出す。
    SC8850_ROMS=... local/venv/bin/python local/analysis/bugcheck/b44_ram.py"""
import os, sys, subprocess, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'common')); sys.path.insert(0, os.path.join(ROOT, 'tools'))
import xp_probe as X
XGON = 'f0 43 10 4c 00 00 7e 00 f7'
TEXT = 'f0 43 10 4c 06 00 00 ' + ' '.join(f'{b:02x}' for b in b'HELLO SC-8850') + ' f7'
NRPN = ['b9 63 14', 'b9 62 24', 'b9 06 20']          # ch10 のドラムの Cutoff (鍵 36) を 32
def ram(msgs):
    tmp = tempfile.mkdtemp(); r = os.path.join(tmp, 'r.bin')
    lines = ['writes 0', 'wait 3200'] + sum([[f'midi {m}', 'wait 3200'] for m in msgs], []) + [f'dumpram {r}']
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), os.path.join(tmp, 'a.raw')], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    return open(r, 'rb').read()
def area(m, lo, hi):
    return m[lo - 0x1000000:hi - 0x1000000]
a = ram([XGON]); b = ram([XGON, TEXT] + NRPN + ['b9 65 7f', 'b9 64 7f'])
lo, hi = 0x1010c00, 0x1012c00
print('XG On のあと、表の中で 0x40 でない所:', sum(1 for x in area(a, lo, hi) if x != 0x40), 'バイト')
d = [lo + i for i, (x, y) in enumerate(zip(area(a, lo, hi), area(b, lo, hi))) if x != y]
print('文字表示と NRPN のあと、表の中で変わった所:', len(d), 'バイト', (hex(d[0]), hex(d[-1])) if d else '')
for nm, at in (('新しい xgdisp', 0x1007000), ('新しい xgnrpn', 0x1007200)):
    print(f'{nm} ({hex(at)}) の頭:', area(b, at, at + 16).hex(' '))

# 液晶: XG の文字表示と 16×16 の絵が出るか (0154 と同じ形か)。引数 lcd で
if len(sys.argv) > 1 and sys.argv[1] == 'lcd':
    BMP = 'f0 43 10 4c 07 00 00 ' + ' '.join(['7f'] * 16 + ['55'] * 16 + ['60'] * 16) + ' f7'
    def lcd(msgs, letter):
        tmp = tempfile.mkdtemp(); p = os.path.join(tmp, 'l.pbm')
        lines = ['writes 0', 'wait 200000'] + sum([[f'midi {m}', 'wait 6400'] for m in msgs], []) + ['wait 32000', f'lcd {p}']
        subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), os.path.join(tmp, 'a.raw')], input='\n'.join(lines) + '\n', text=True, capture_output=True)
        t = open(p).read().split(); w, h = int(t[1]), int(t[2])
        return [row for row in t[3:3 + h]]
    for name, msgs in (('文字', [XGON, TEXT]), ('絵', [XGON, BMP])):
        im = lcd(msgs, name)
        print(f'== {name}: 黒の点 {sum(r.count("1") for r in im)}')
        for r in im: print('   ' + r.replace('1', '#').replace('0', '.'))

# 音: ポート C の Drum2 (セットアップ 5、ch1 に CC0 = 127) の鍵 25〜34 を、文字表示とポート A のドラムの NRPN の前と後で鳴らす。引数 sound で
if len(sys.argv) > 1 and sys.argv[1] == 'sound':
    import numpy as np
    for key in range(25, 35):
        tmp = tempfile.mkdtemp(); raw = os.path.join(tmp, 'a.raw')
        hit = [f'midip 2 90 {key:02x} 64', 'wait 16000', f'midip 2 80 {key:02x} 00', 'wait 16000']
        lines = ['writes 0', 'wait 3200', f'midi {XGON}', 'wait 6400'] + [f'midip 2 {m}' for m in ('b0 00 7f', 'b0 20 00', 'c0 00', 'b0 5b 00', 'b0 5d 00')] + \
                ['wait 3200'] + hit + [f'midi {TEXT}', 'wait 3200'] + [f'midi {m}' for m in NRPN] + ['wait 3200'] + hit
        subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), raw], input='\n'.join(lines) + '\n', text=True, capture_output=True)
        a = np.fromfile(raw, np.float32).reshape(-1, 2)
        nz = np.nonzero(np.abs(a).max(1) > 1e-6)[0]
        if not len(nz): print(f'鍵 {key}: 音なし'); continue
        cut = np.nonzero(np.diff(nz) > 3200)[0]; st = [nz[0]] + list(nz[cut + 1])
        if len(st) < 2: print(f'鍵 {key}: 塊が {len(st)} 個'); continue
        x, y = a[st[0]:st[0] + 8000], a[st[1]:st[1] + 8000]
        d = 20 * np.log10(np.sqrt(((x - y) ** 2).mean()) / np.sqrt((x ** 2).mean()) + 1e-12)
        print(f'鍵 {key} (セットアップ 5): 前と後の差 {d:.1f} dB (−240 なら同じ音)')
