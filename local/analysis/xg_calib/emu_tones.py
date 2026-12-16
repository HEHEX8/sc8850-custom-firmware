#!/usr/bin/env python3
"""エミュで音色を voice_levels.py と同じ刺激 (C3 / C5、強さ 100、0.5 秒、All Sound Off) で鳴らし、音色の形の物差しを出す (第 112 回、近い音色を探す)。

物差し (feat): 音の出だしから 0.05〜0.5 秒の 1/3 オクターブ (63 Hz〜12.5 kHz、31 帯) の dB を平均 0 にしたもの (形)、
  10 ms ごとの大きさ (0〜0.5 秒、最大を 0 dB) の 50 点 (時間の形)、0.15〜0.5 秒の大きさ (dB)。
  gs: GS の 4 つのマップの音色 (重なりを除く 1612) を GS モードで。xg: 8850 の XG の写し方 (XG モード、MU2000 の一覧の音色)。

    local/venv/bin/python emu_tones.py gs|xg PROGRAM.bin DATA.bin      → results/emu_tones_<種類>.json
"""
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
import numpy as np

sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools')
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_xgdata_check as C  # noqa: E402

SR = 32000
BATCH, SLOT, KEYS = 40, 1.3, (48, 72)
BANDS = [63 * 2 ** (k / 3) for k in range(31)]
GS_RESET = 'midi f0 41 10 42 12 40 00 7f 00 41 f7'


def feat(x, t):
    """x: (n, 2)、t: 音の出だしの秒"""
    s = int(t * SR)
    y = x[s:s + int(0.5 * SR)]
    p = np.sum(y ** 2, 1)
    n = len(p) // 320
    env = 10 * np.log10(p[:n * 320].reshape(n, 320).mean(1) + 1e-20)
    lvl = float(10 * np.log10(np.mean(p[int(0.15 * SR):]) + 1e-20))
    seg = y[int(0.05 * SR):].mean(1)
    F = np.abs(np.fft.rfft(seg * np.hanning(len(seg)))) ** 2
    f = np.fft.rfftfreq(len(seg), 1 / SR)
    b = np.array([10 * np.log10(F[(f >= c / 2 ** (1 / 6)) & (f < c * 2 ** (1 / 6))].sum() + 1e-20) for c in BANDS])
    b = np.maximum(b, b.max() - 60)          # とても小さい帯域 (−200 dB) で平均が引っぱられないよう、いちばん大きい帯域の 60 dB 下で止める
    env = np.maximum(env, env.max() - 60)
    return dict(level=lvl, shape=(b - b.mean()).round(2).tolist(), env=(env - env.max()).round(1).tolist())


def script(sel, reset):
    """sel: [(msb, lsb, pc)]。刺激の 0 秒は 'wait' の合計で決まる"""
    lines = ['wait 3200', reset, 'wait 16000', 'midi b0 5b 00', 'midi b0 5d 00', 'midi b0 5e 00', 'midi b0 07 64', 'midi b0 0b 7f', 'midi b0 0a 40', 'wait 3200']
    t0 = (3200 + 16000 + 3200) / SR
    for msb, lsb, pc in sel:
        lines += [f'midi b0 00 {msb:02x}', f'midi b0 20 {lsb:02x}', f'midi c0 {pc:02x}', 'midi b0 07 64', 'wait 3200']   # 0.1 秒。CC7 は音色のあと (XG の CC7 の倍率、Build 0128)
        for key in KEYS:
            lines += [f'midi 90 {key:02x} 64', 'wait 16000', f'midi 80 {key:02x} 00', 'midi b0 78 00', 'wait 3200']   # 0.5 + 0.1 秒
        lines += ['wait 0']
    return lines, t0


def render(prog, data, sel, reset):
    roms = C.romdir(data, prog)
    lines, t0 = script(sel, reset)
    w = tempfile.mktemp(suffix='.f32')
    subprocess.run([X.DRIVER, roms, X.WAVE, '/dev/null', w], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    a = np.fromfile(w, np.float32).reshape(-1, 2).astype(float)
    os.remove(w)
    out = []
    for k in range(len(sel)):
        base = t0 + k * (0.1 + 2 * 0.6)
        out.append([feat(a, base + 0.1 + 0.6 * j) for j in range(len(KEYS))])
    return out


def gs_candidates():
    d = json.load(open('../../definitions/sc8850_maps_all.json'))
    seen = {}
    for lsb in ('1', '2', '3', '4'):
        for e in d['maps'][lsb]:
            if e['msb'] < 126:
                seen.setdefault(e['table_entry'], (e['msb'], int(lsb), e['program'] - 1, e['name']))
    return seen


if __name__ == '__main__':
    kind, prog, data = sys.argv[1], sys.argv[2], sys.argv[3]
    if kind == 'gs':
        cand = gs_candidates()
        keys = list(cand)
        sel = [cand[k][:3] for k in keys]
        reset = GS_RESET
    else:
        vs = json.load(open('../../definitions/xg_voices_mu2000.json'))
        keys = [f"{v['msb']} {v['lsb']} {v['program']}" for v in vs]
        sel = [(v['msb'], v['lsb'], v['program'] - 1) for v in vs]
        reset = C.XG_ON
    jobs = [(i, sel[i:i + BATCH]) for i in range(0, len(sel), BATCH)]
    res = {}
    with ThreadPoolExecutor(4) as ex:
        for i, r in zip([j[0] for j in jobs], ex.map(lambda j: render(prog, data, j[1], reset), jobs)):
            for k, f in enumerate(r):
                key = keys[i + k]
                res[key] = dict(sel=list(sel[i + k]), feat=f, **({'name': cand[key][3]} if kind == 'gs' else {}))
            print(i, len(res), flush=True)
    json.dump(res, open(f'results/emu_tones_{kind}.json', 'w'))
