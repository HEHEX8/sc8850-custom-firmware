#!/usr/bin/env python3
"""立ち上がりの遅い XG の音色の大きさを、長い音で MU1000 で測る (第 112 回)。voice_levels.py の 0.5 秒では大きさの窓が立ち上がりの途中にかかった音色。
各音色で C4 を強さ 100 で 2.0 秒 (離したら All Sound Off)、大きさは 1.0〜1.9 秒のエネルギー (左右の合計、dB)。8850 側はエミュ (emu_slow で同じ刺激)。

    local/venv/bin/python slow_levels.py mu      → results/slow_levels.json (追記)
"""
import json
import os
import sys
import numpy as np
import dual as D
import voice_levels as V
import tone_match as TM

SLOT, BATCH = 2.3, 30
PATH = 'results/slow_levels.json'


def slow_voices():
    """どちらかの台で音の山が 0.3 秒より後に来る音色 (voice_fit.py と同じ判定)"""
    import emu_tones  # noqa: F401
    xg = json.load(open('results/emu_tones_xg_d0003.json'))
    mu_f = TM.hw_feats('mu')
    late = lambda fs: any(int(np.argmax(f['env'])) > 30 for f in fs)
    return [v for v in V.VOICES if f"{v['msb']} {v['lsb']} {v['program']}" in mu_f
            and (late(xg[f"{v['msb']} {v['lsb']} {v['program']}"]['feat']) or late(mu_f[f"{v['msb']} {v['lsb']} {v['program']}"]))]


def events(vs):
    ev = [(-1.0, bytes.fromhex('b0 5b 00')), (-0.98, bytes.fromhex('b0 5d 00')), (-0.96, bytes.fromhex('b0 5e 00')), (-0.92, bytes.fromhex('b0 0b 7f')),
          (-0.9, bytes.fromhex('b0 0a 40'))]
    for k, v in enumerate(vs):
        t = k * SLOT
        ev += [(t, bytes([0xb0, 0, v['msb']])), (t + 0.005, bytes([0xb0, 32, v['lsb']])), (t + 0.01, bytes([0xc0, v['program'] - 1])),
               (t + 0.02, bytes.fromhex('b0 07 64')), (t + 0.1, bytes([0x90, 60, 100])), (t + 2.1, bytes([0x80, 60, 0])), (t + 2.105, bytes.fromhex('b0 78 00'))]
    return ev


def level(a, t):
    s, e = int((0.42 + t + 1.1) * 32000), int((0.42 + t + 2.0) * 32000)
    return float(10 * np.log10(np.mean(np.sum(a[s:e] ** 2, 1)) + 1e-20))


if __name__ == '__main__':
    vs = slow_voices()
    out = json.load(open(PATH)) if os.path.exists(PATH) else {}
    todo = [v for v in vs if f"{v['msb']} {v['lsb']} {v['program']}" not in out]
    print('遅い音色', len(vs), '残り', len(todo), flush=True)
    for b in range(0, len(todo), BATCH):
        part = todo[b:b + BATCH]
        r = D.run(f'slow_{b}', events(part), len(part) * SLOT + 0.5, setup_wait=2.0, devs=('mu',))['mu']
        for k, v in enumerate(part):
            out[f"{v['msb']} {v['lsb']} {v['program']}"] = dict(name=v['name'], mu=level(r, k * SLOT))
        json.dump(out, open(PATH, 'w'), indent=1, ensure_ascii=False)
        print(b, len(out), flush=True)


def emu_levels(prog, data):
    """8850 の側: エミュで同じ刺激 (BATCH ずつ、4 本並べて)。刺激の 0 秒 = エミュの開始から T0 秒"""
    import subprocess
    import tempfile
    from concurrent.futures import ThreadPoolExecutor
    import sys as _s
    _s.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools')
    import toolpath  # noqa: F401
    import xp_probe as X
    import sc8850_xgdata_check as C
    vs = slow_voices()
    T0 = 2.0

    def one(part):
        roms = C.romdir(data, prog)
        ev = sorted(events(part), key=lambda e: e[0])
        lines, now = ['wait 3200', C.XG_ON], 0.1
        for t, m in ev:
            tt = T0 + t
            if tt > now:
                lines.append(f'wait {int(round((tt - now) * 32000))}')
                now = tt
            lines.append('midi ' + m.hex(' '))
        lines.append(f'wait {int((len(part) * SLOT + 0.5) * 32000)}')
        w = tempfile.mktemp(suffix='.f32')
        subprocess.run([X.DRIVER, roms, X.WAVE, '/dev/null', w], input='\n'.join(lines) + '\n', text=True, capture_output=True)
        a = np.fromfile(w, np.float32).reshape(-1, 2).astype(float)
        os.remove(w)
        out = {}
        for k, v in enumerate(part):
            s, e = int((T0 + k * SLOT + 1.1) * 32000), int((T0 + k * SLOT + 2.0) * 32000)
            out[f"{v['msb']} {v['lsb']} {v['program']}"] = float(10 * np.log10(np.mean(np.sum(a[s:e] ** 2, 1)) + 1e-20))
        return out

    res = {}
    with ThreadPoolExecutor(4) as ex:
        for r in ex.map(one, [vs[i:i + BATCH] for i in range(0, len(vs), BATCH)]):
            res.update(r)
    return res
