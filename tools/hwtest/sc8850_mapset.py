#!/usr/bin/env python3
"""ALL の INST MAP (機種の上限) を外から切り替える / 問い合わせる (改造版 Build 0152 から、第 117 回 2026-12-15)。

    local/venv/bin/python tools/hwtest/sc8850_mapset.py [55|88|88pro|8850|1-4] [--port "Part A"]

引数なしは問い合わせだけ。送るのは F0 41 10 45 12 30 11 00 v sum F7 (v = 1 SC-55 / 2 SC-88 / 3 SC-88Pro / 4 SC-8850 = 上限なし)。
返事 F0 41 10 45 12 30 7F 11 m sum F7 の m (今の値) を出す。DAW などから送るときは、上の SysEx をそのまま使える
(チェックサム: 30 11 00 v の和を 128 から引いた下位 7 ビット。v = 1 → 3E、2 → 3D、3 → 3C、4 → 3B)。
全 64 パートの TONE MAP-0 を書くので、GS リセットやモードの切り替えでは消えない。曲が 40 4x 01 を送ると、そのパートは曲の値になる。
鳴っている音色は次のプログラム・チェンジ / バンク・セレクトから変わる (曲の頭で送れば頭から効く)。
"""
import argparse
import os
import subprocess

ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
SYSEXIO = os.path.join(ROOT, 'local', 'bin', 'sysexio')
NAMES = {'55': 1, 'sc55': 1, '88': 2, 'sc88': 2, '88pro': 3, 'sc88pro': 3, '8850': 4, 'sc8850': 4, 'off': 4}
LABEL = {1: 'SC-55', 2: 'SC-88', 3: 'SC-88Pro', 4: 'SC-8850 (上限なし)'}


def msg(v=None):
    body = [0x30, 0x11, 0x00] + ([v] if v is not None else [])
    return [0xF0, 0x41, 0x10, 0x45, 0x12] + body + [(-sum(body)) & 0x7F, 0xF7]


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('map', nargs='?')
    ap.add_argument('--port', default='Part A')
    a = ap.parse_args()
    v = None
    if a.map:
        v = NAMES.get(a.map.lower().replace('-', ''), None)
        if v is None:
            v = int(a.map)
        assert 1 <= v <= 4, '1〜4 (55 / 88 / 88pro / 8850)'
    m = ' '.join(f'{b:02x}' for b in msg(v))
    r = subprocess.run([SYSEXIO, a.port, m, 'listen:1.0'], capture_output=True, text=True)
    got = [l for l in r.stdout.splitlines() if '30 7f 11' in l.lower() or '30 7F 11' in l]
    if not got:
        print('返事なし (0152 より前の版か、ポートが違う)', r.stdout[-300:], r.stderr[-300:])
    else:
        b = got[-1].split()
        i = [k for k in range(len(b) - 2) if b[k].lower() == '7f' and b[k + 1] == '11'][0]
        cur = int(b[i + 2], 16)
        print('今の機種の上限:', LABEL.get(cur, cur))
