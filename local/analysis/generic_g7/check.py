#!/usr/bin/env python3
"""汎用版 G0007 をエミュで確かめる (2026-12-16、方針: 専用の SysEx を要るものは抜く、ALL モードの仕様変更・ROM の吸い出し・USB の書き換え・
改造 ROM の起動画面は入れる)。
  1. 起動画面: 電源を入れてからの液晶を何回か撮る (work/boot_N.pbm)
  2. 30 11 (外からの上限の切り替え) が効かないこと、TONE MAP-0 (40 4x 01) を GS の SysEx で 1 にしたとき規格の表示が反転し、音が SC-55 のマップになること
    SC8850_ROMS=<像> local/venv/bin/python local/analysis/generic_g7/check.py"""
import os, subprocess, sys, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'common')); sys.path.insert(0, os.path.join(ROOT, 'tools'))
import xp_probe as X
W = os.path.join(HERE, 'work'); os.makedirs(W, exist_ok=True)
def gs(addr, data):
    body = list(addr) + list(data); return 'f0 41 10 42 12 ' + ' '.join(f'{b:02x}' for b in body) + f' {(128 - sum(body) % 128) % 128:02x} f7'
GSR = 'f0 41 10 42 12 40 00 7f 00 41 f7'
MAPSET55 = 'f0 41 10 45 12 30 11 00 01 3e f7'
def pbm(path):
    t = open(path).read().split(); w, h = int(t[1]), int(t[2])
    return np.array([[c == '1' for c in row] for row in t[3:3 + h]], np.uint8).reshape(h, w)
def run(lines, lcd_at=(), audio=False):
    """lines の後に液晶を撮る。lcd_at: 起動からの標本数ごとに撮る (起動画面用)"""
    tmp = tempfile.mkdtemp(); shots = []
    body = ['writes 0']
    t = 0
    for k, at in enumerate(lcd_at):
        body += [f'wait {at - t}', f'lcd {tmp}/b{k}.pbm']; t = at
        shots.append(f'{tmp}/b{k}.pbm')
    if lines:
        body += ['wait 200000'] + lines + ['wait 32000', f'lcd {tmp}/l.pbm']; shots.append(f'{tmp}/l.pbm')
    raw = os.path.join(tmp, 'a.raw')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), raw], input='\n'.join(body) + '\n', text=True, capture_output=True)
    ims = [pbm(p) if os.path.exists(p) else None for p in shots]
    a = np.fromfile(raw, '<i2').astype(float).reshape(-1, 2) / 32768 if audio and os.path.exists(raw) else None
    return ims, a
def show(im, rows=range(64), cols=range(160)):
    for r in rows: print('   ' + ''.join('#' if im[r, c] else '.' for c in cols))
if __name__ == '__main__':
    print('== 1. 起動画面 (起動から 0.5 / 1.0 / 1.5 / 2.5 / 4.0 秒)')
    ims, _ = run([], lcd_at=[int(s * 32000) for s in (0.5, 1.0, 1.5, 2.5, 4.0)])
    ref = open(os.path.join(ROOT, 'local/firmware/splash/splash_generic.pbm')).read().split()
    want = np.array([[c == '1' for c in row] for row in ref[3:3 + 64]], np.uint8)
    for s, im in zip((0.5, 1.0, 1.5, 2.5, 4.0), ims):
        if im is None: print(f'  {s} 秒: 撮れない'); continue
        print(f'  {s} 秒: 黒の点 {int(im.sum())}、起動画面の絵と同じ点 {(im == want).mean() * 100:.1f} %')
    best = max((im for im in ims if im is not None), key=lambda im: (im == want).mean())
    show(best)
    print('== 2. ALL モードの上限')
    nt = ['wait 16000', 'midi 90 3c 64', 'wait 16000', 'midi 80 3c 00']    # A01 のピアノを 1 音
    for name, lines in (('GS、上限なし', [f'midi {GSR}']),
                        ('GS、30 11 で 55 (汎用版では効かないはず)', [f'midi {GSR}', 'wait 16000', f'midi {MAPSET55}']),
                        ('GS、40 41 01 = 1 (TONE MAP-0 を SC-55 に)', [f'midi {GSR}', 'wait 16000', f'midi {gs((0x40, 0x41, 0x01), [1])}'])):
        ims, a = run(lines + ['wait 16000', 'midi c0 00'] + nt)
        im = ims[-1]
        print(f'  {name}: 左上の黒の割合 {im[11:18, 0:18].mean():.2f}')
        show(im, range(10, 19), range(0, 22))
