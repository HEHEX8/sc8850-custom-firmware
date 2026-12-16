#!/usr/bin/env python3
"""ROM SF2 第 2 版の正解データ: エミュで音色を鳴らし、ファームが XP のボイスに書いた値をすべて記録する。

全マップ (SC-55 / 88 / 88Pro / 8850、CM-64 を含む) の音色を ROM のレコード単位で重複なく選び、
鍵 × ベロシティの格子で 1 音ずつ鳴らす。状態は実機の収録と同じ (xp_probe.normalize_state、
エフェクトのレベル 0、CC7/11 127、パン 64、送り 0)。

    local/venv/bin/python tools/sf2/v2/regcap.py <出力ディレクトリ> [--only 'kind:index' ...] [-j 8] [--limit N]

出力: 音色ごとに <kind>_<index>.npz
  writes   int64 (n, 6): 時刻 (サンプル、32 kHz、そのノートのノート・オンから), チップ, バンク, ボイス, 値, ノート番号
  notes    int64 (m, 4): 鍵, ベロシティ, 保持 (サンプル), 終わり (サンプル、ノート・オンから)
  info     JSON 文字列: 選んだマップ・バンク・プログラム、名前、rom_tone
xptrace の書き込みフックが拾うのは XP の 2 チップへの書き込みすべて (ボイスのレジスター、ミキサー)。
"""
import argparse
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..')
SR = 32000
KEYS = (24, 36, 48, 60, 72, 84, 96, 108)
VELS = (20, 50, 80, 110, 127)
HOLD = 2.0      # 押さえる秒
TAIL = 2.5      # 離鍵後の秒 (この後 All Sound Off)


def contents():
    """ROM のレコード → 最初に見つかった選び方 (マップ, MSB, プログラム)。8850 マップを優先する。"""
    d = json.load(open(os.path.join(ROOT, 'local', 'definitions', 'sc8850_maps_all.json')))
    out = {}
    for m in ('4', '3', '2', '1'):
        for t in d['maps'][m]:
            r = t.get('rom_tone') or {}
            key = f"{r.get('kind', '?').replace(' ', '-')}:{r.get('index')}"
            if key not in out:
                out[key] = {'map': int(m), 'msb': t['msb'], 'program': t['program'], 'name': t['name'], 'rom_tone': r}
    return out


def script_for(c, keys, vels, pre=()):
    s = X.Script()
    s.writes(0)
    for m in X.normalize_state():
        s.midi(m)
    s.wait(0.3)
    s.program(0, c['msb'], c['map'], c['program'] - 1)
    for cc, v in ((7, 127), (11, 127), (10, 64), (91, 0), (93, 0), (94, 0)):
        s.midi(bytes([0xB0, cc, v]))
    for m in pre:                               # --pre: 音の前に送る MIDI (コントローラー、NRPN、SysEx)
        s.midi(m)
    s.wait(0.3)
    s.writes(1)
    for k in keys:
        for v in vels:
            s.note(0, k, v, HOLD, TAIL, f'n {k} {v}')
            s.midi(bytes([0xB0, 120, 0]))       # All Sound Off: 次の音に余韻を残さない
            s.wait(0.05)
    return s


def capture(args):
    key, c, out, keys, vels, pre, tag = args
    path = os.path.join(out, key.replace(':', '_') + tag + '.npz')
    if os.path.exists(path):
        return key, 'skipped', 0
    t0 = time.time()
    segs, _ = X.run(script_for(c, keys, vels, pre))
    rows, notes = [], []
    for i, (label, s) in enumerate(segs.items()):
        _, k, v = label.split()
        on = s['on']
        for (t, chip, bank, voice, value) in s['writes']:
            rows.append((t - on, chip, bank, voice, value, i))
        notes.append((int(k), int(v), s['off'] - on, s['end'] - on))
    tmp = path + '.tmp.npz'
    np.savez_compressed(tmp, writes=np.array(rows, np.int64).reshape(-1, 6), notes=np.array(notes, np.int64),
                        info=json.dumps(dict(c, pre=[m.hex() for m in pre])))
    os.replace(tmp, path)
    return key, f'{len(notes)} notes, {len(rows)} writes', time.time() - t0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--only', action='append', help="'kind:index' (例 4-partial:0)")
    ap.add_argument('-j', type=int, default=8)
    ap.add_argument('--limit', type=int)
    ap.add_argument('--keys', help='鍵 (カンマ区切り)')
    ap.add_argument('--vels', help='ベロシティ (カンマ区切り)')
    ap.add_argument('--pre', help="音の前に送る MIDI (16 進、メッセージを ';' で区切る。例 'b0 63 01;b0 62 63;b0 06 4a')")
    ap.add_argument('--tag', default='', help='出力ファイル名に付ける印 (例 _atk74)')
    a = ap.parse_args()
    keys = tuple(int(x) for x in a.keys.split(',')) if a.keys else KEYS
    vels = tuple(int(x) for x in a.vels.split(',')) if a.vels else VELS
    pre = [bytes.fromhex(m) for m in a.pre.split(';')] if a.pre else []
    cs = contents()
    items = [(k, c) for k, c in cs.items() if not a.only or k in a.only]
    if a.limit:
        items = items[:a.limit]
    os.makedirs(a.out, exist_ok=True)
    json.dump(cs, open(os.path.join(a.out, 'contents.json'), 'w'), indent=1)
    t0 = time.time()
    with ProcessPoolExecutor(a.j) as ex:
        for i, (k, msg, sec) in enumerate(ex.map(capture, [(k, c, a.out, keys, vels, pre, a.tag) for k, c in items]), 1):
            print(f'[{i}/{len(items)}] {k}: {msg} ({sec:.0f} s) {(time.time() - t0) / 60:.1f} min', flush=True)


if __name__ == '__main__':
    main()
