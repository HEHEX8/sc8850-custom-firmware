#!/usr/bin/env python3
"""Every insertion EFX parameter value as the SC-8850's own panel shows it (exercises the EFX parameter display
code at 0x208000-0x20c000, never run by the earlier coverage jobs).

For each EFX type (data ROM 0x197998: 20 B per type, MSB, LSB, 0, 0, name): select it by SysEx, open
[EFFECTS] -> F4 -> F2 (EFX), and for each parameter move the cursor there ([VARIATION]), turn it down to the minimum, then turn the encoder one step at a time, reading
the LCD after each step with the ROM font (tools/sc8850_ui.ocr_list).

    local/venv/bin/python tools/dsp/sc8850_efx_display.py OUT_DIR [type numbers]   -> OUT_DIR/efx_display.json
"""
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import xp_probe as X  # noqa: E402
from sc8850_ui import Ui, ocr_list, pbm  # noqa: E402

STEPS = 128
NPARAM = 24


def types():
    d = open(os.path.join(paths.ROMS, 'sc8850_data.bin'), 'rb').read()
    out = []
    for k in range(65):
        e = d[0x197998 + 20 * k:0x197998 + 20 * (k + 1)]
        out.append((k, e[0], e[1], e[4:20].decode('latin-1').strip()))
    return out


def gs(addr, data):
    b = list(addr) + list(data)
    return bytes([0xf0, 0x41, 0x10, 0x42, 0x12] + b + [(128 - sum(b) % 128) % 128, 0xf7])


def job(args):
    out, (k, msb, lsb, name) = args
    work = os.path.join(out, f'efx{k:02d}')
    u = Ui()
    u.midi(gs([0x40, 0x03, 0x00], [msb, lsb]))
    u.wait(0.6)
    u.press('Exit')
    u.press('Effects')
    u.press('F4')
    u.press('F2')
    u.shot('type')
    for p in range(1, NPARAM + 1):
        u.press('Variation', after=0.15)
        for _ in range(STEPS):
            u.encoder(-1, after=0.01)
        u.wait(0.3)
        u.shot(f'p{p}_0')
        for s in range(1, STEPS):
            u.encoder(1, after=0.25)
            u.shot(f'p{p}_{s}')
    u.run(work)
    res = {'type': k, 'msb': msb, 'lsb': lsb, 'name': name, 'header': ocr_list(pbm(os.path.join(work, 'type.pbm'))), 'params': []}
    for p in range(1, NPARAM + 1):
        seq = []
        for s in range(STEPS):
            lines = ocr_list(pbm(os.path.join(work, f'p{p}_{s}.pbm')))
            cur = next((l for l in lines if '[' in l), None)
            seq.append(cur)
        res['params'].append(seq)
    shutil.rmtree(work)
    return res


if __name__ == '__main__':
    out = sys.argv[1]
    want = {int(x) for x in sys.argv[2:]}
    items = [(out, t) for t in types() if not want or t[0] in want]
    path = os.path.join(out, 'efx_display.json')
    allres = json.load(open(path)) if os.path.exists(path) else {}
    with ThreadPoolExecutor(8) as ex:
        for r in ex.map(job, items):
            allres[str(r['type'])] = r
            json.dump(allres, open(path, 'w'))
            print(r['type'], r['name'], r['header'][0] if r['header'] else '', flush=True)
