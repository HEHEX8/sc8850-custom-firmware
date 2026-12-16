#!/usr/bin/env python3
"""エミュでドラム・キットを drum_levels.py と同じ刺激 (鍵 27〜87、強さ 100、0.1 秒で離し 0.45 秒で All Sound Off) で鳴らし、鍵ごとの物差しを出す (第 112 回)。
gs: GS のマップ (LSB 1〜4 の行 3 / 2 / 1 / 0) の全キット (GS モード)、xg: XG のキット (XG モード、drum_levels.KITS)。
大きさ = 打った瞬間から 0.25 秒のエネルギー、形は emu_tones.feat。キットのレコード番号も残す (差し替えの候補を鍵ごとに楽器で引くため)。

    local/venv/bin/python emu_kits.py gs|xg PROGRAM.bin DATA.bin      → results/emu_kits_<種類>.json
"""
import json
import os
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import numpy as np

sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools/custom')
sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools')
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_xgdata_check as C  # noqa: E402
import sc8850_xgdata as XD  # noqa: E402
import emu_tones as E  # noqa: E402
import drum_levels as DL  # noqa: E402

SR = 32000


def render(prog, data, msb, lsb, pc, reset):
    roms = C.romdir(data, prog)
    lines = ['wait 3200', reset, 'wait 16000', f'midi b9 00 {msb:02x}', f'midi b9 20 {lsb:02x}', f'midi c9 {pc:02x}', 'midi b9 5b 00', 'midi b9 5d 00',
             'midi b9 5e 00', 'midi b9 07 64', 'midi b9 0a 40', 'wait 6400']
    t0 = (3200 + 16000 + 6400) / SR
    for key in DL.KEYS:
        lines += [f'midi 99 {key:02x} 64', 'wait 3200', f'midi 89 {key:02x} 00', 'wait 11200', 'midi b9 78 00', 'wait 1600']   # 0.1 + 0.35 + 0.05 秒
    w = tempfile.mktemp(suffix='.f32')
    subprocess.run([X.DRIVER, roms, X.WAVE, '/dev/null', w], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    a = np.fromfile(w, np.float32).reshape(-1, 2).astype(float)
    os.remove(w)
    out = {}
    for k, key in enumerate(DL.KEYS):
        t = t0 + k * DL.SLOT
        y = a[int(t * SR):int((t + 0.25) * SR)]
        out[str(key)] = dict(level=float(10 * np.log10(np.mean(np.sum(y ** 2, 1)) + 1e-20)), **{q: v for q, v in E.feat(a, t).items() if q != 'level'})
    return out


def gs_kits(img):
    slot2rec = struct.unpack('>128H', img[XD.KIT_SLOT:XD.KIT_SLOT + 256])
    out = {}
    for lsb, row in ((1, 3), (2, 2), (3, 1), (4, 0)):
        pcs = img[XD.KIT_ROW + 0x80 * row:XD.KIT_ROW + 0x80 * row + 0x80]
        for pc, s in enumerate(pcs):
            if s != 0xff:
                out.setdefault(slot2rec[s], (127, lsb, pc))      # 同じレコードは 1 度だけ
    return out


if __name__ == '__main__':
    kind, prog, data = sys.argv[1], sys.argv[2], sys.argv[3]
    img = open(data, 'rb').read()
    if kind == 'gs':
        jobs = [(str(rec), sel, 'midi f0 41 10 42 12 40 00 7f 00 41 f7') for rec, sel in gs_kits(img).items()]
    else:
        jobs = [(k, (int(k.split()[0]), 0, int(k.split()[1])), C.XG_ON) for k in DL.KITS]
    res = {}
    with ThreadPoolExecutor(4) as ex:
        for (name, sel, _), r in zip(jobs, ex.map(lambda j: render(prog, data, *j[1], j[2]), jobs)):
            res[name] = dict(sel=list(sel), keys=r)
    json.dump(res, open(f'results/emu_kits_{kind}.json', 'w'))
    print(kind, len(res))
