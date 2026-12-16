#!/usr/bin/env python3
"""TVA エンベロープの模型 (fw_env) を正解データ (regcap.py の .npz) と突き合わせる。

    local/venv/bin/python tools/sf2/v2/check_tva.py <regs ディレクトリ or .npz ...> [--verbose]

ボイスごとに音量の目的値 (XP 0x1500 の値 >> 2) の列を、書き込みの順に模型の刻みの列と比べる。
どのパーシャルのボイスかは、両方の候補で模型を回して差の小さい方を採る。
基準の対数レベル (RAM 0x01000b58) は最初の目的値から逆に求める (レベルの合成は別に検証する)。
"""
import glob
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import fw_env as F  # noqa: E402

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
import toolpath  # noqa: E402,F401
from sc8850_rom import TONES  # noqa: E402

AMPS = None
MODEL_BASE = '--model-base' in sys.argv


def amps():
    global AMPS
    if AMPS is None:
        AMPS = np.array([F.att_to_amp(a) for a in range(65536)])
    return AMPS


def partials_of(info):
    """rom_tone → パーシャルの 0x6e バイトの一覧と見出し。"""
    r = info['rom_tone']
    d = F.drom()
    if r['kind'] == '4-partial':
        o = 0xa5100 + r['index'] * 0x1e8
        return d[o + 0x0c:o + 0x30], [d[o + p:o + p + 0x6e] for p in (0x30, 0x9e, 0x10c, 0x17a)]
    o = TONES + r['index'] * 256
    return d[o + 0x0c:o + 0x24], [d[o + p:o + p + 0x6e] for p in (0x24, 0x92)]


def simulate(P, key, vel, base, hold_t, times, overlay=False, offs=(0, 0, 0)):
    """書き込みの時刻 times (ノート・オンから、サンプル) ごとの模型の出力。最初の書き込みは L1 の目的値 (または段 1 の始め)。"""
    A = F.LEVEL_ATT()
    L = list(P[0x5a:0x5e])
    T = list(P[0x5e:0x63])
    tv = F.tva_velocity(vel, P)
    kf = F.keyfollow_factor(F.tva_key_curve(P[0x65], key), P[0x67])
    kf5 = F.keyfollow_factor(F.tva_key_curve(P[0x66], key, True), P[0x68])
    v12, v35 = F.velocity_factor(tv, P[0x69]), F.velocity_factor(tv, P[0x6a])
    fac = [(kf, v12), (kf, v12), (kf, v35), (kf, v35), (kf5, v35)]
    tgt = [F.att_to_amp(base - A[x]) if base - A[x] > 0 else 0 for x in L]
    # 時間の補正 (0x01000b5c): アタックは T1・T2、ディケイは T3・T4、リリースは T5
    off = [offs[0], offs[0], offs[1], offs[1], offs[2]]

    # ノート・オンで段 1 を 1 回進める (0xdb4c)。以後は刻みの頭で、終わった段なら次の段を組み立ててから進める (0xdbe2)
    seg = F.Segment(0, tgt[0], F.time_ms(T[0], off[0], *fac[0]), T[0] & 0x80)
    st = 0
    out = []
    released = False
    for j, t in enumerate(times):
        if j > 0:
            if not released and t >= hold_t:
                released = True
                if overlay:
                    # 見出し +01 bit 1: 本体のエンベロープは進め続け、別の段 (0xffff → 0、T5) を掛ける (0xdc2a〜)
                    rel = F.Segment(0xffff, 0, F.time_ms(T[4], off[4], *fac[4]), T[4] & 0x80)
                else:
                    seg = F.Segment(seg.out, 0, F.time_ms(T[4], off[4], *fac[4]), T[4] & 0x80)
                    st = 5
            if overlay and released:
                if seg.done and st < 3:
                    st += 1
                    seg = F.Segment(seg.out, tgt[st], F.time_ms(T[st], off[st], *fac[st]), T[st] & 0x80)
                o = seg.out if seg.done else seg.tick(1)
                r = rel.out if rel.done else rel.tick(1)
                out.append((o * r) >> 16)
                continue
            if seg.done and st < 3:
                st += 1
                seg = F.Segment(seg.out, tgt[st], F.time_ms(T[st], off[st], *fac[st]), T[st] & 0x80)
            elif seg.done:
                out.append(seg.out)
                continue
        out.append(seg.tick(1))
    return np.array(out)


def check_file(path, verbose=False, offs=(0, 0, 0)):
    d = np.load(path)
    w, notes, info = d['writes'], d['notes'], json.loads(str(d['info']))
    hdr, parts = partials_of(info)
    res = []
    for i, (key, vel, hold, end) in enumerate(notes):
        sel = (w[:, 5] == i) & (w[:, 2] == 0x1500)
        vs = sorted(set(map(tuple, w[sel][:, [1, 3]])))
        for vo in vs:
            n = w[sel & (w[:, 1] == vo[0]) & (w[:, 3] == vo[1])]
            if len(n) < 5:
                continue
            n = n[n[:, 0] < end]
            # ボイスの打ち切り (サンプルの終わりなど): 大きな値からいきなり 0 になり、その後ずっと 0 なら、そこから後は比べない
            vv = (n[:, 4] & ~1) >> 2
            nz = np.flatnonzero(vv)
            if len(nz) and nz[-1] + 1 < len(vv):
                k = nz[-1]
                if k > 0 and vv[k] * 8 < vv[k - 1] and vv[k - 1] > 16:
                    k -= 1                  # 打ち切りの 1 段目 (小さな値) も外す
                if vv[k] > 16:
                    n = n[:k + 1]
            if len(n) > 3 and ((n[-1, 4] & ~1) >> 2) == 0:
                n = n[:-1]          # 消え切った後の片付け (目的値 0)
            if len(n) < 5:
                continue
            t = n[:, 0]
            v = ((n[:, 4] & ~1) >> 2).astype(np.int64)
            best = None
            for pi, P in enumerate(parts):
                if F.tva_velocity(vel, P) is None:
                    continue
                # 基準の対数レベル: 最大値から逆算した値の付近を粗く → 細かく探す (レベルの合成は別に検証する)
                ov = bool(hdr[1] & 2)
                b0 = int(np.searchsorted(amps(), int(v.max())))
                if MODEL_BASE:
                    bb = F.tva_base(P, hdr, int(key), int(vel))
                    m = simulate(P, int(key), int(vel), bb, int(hold), t, ov, offs)
                    e = np.abs(v - m)
                    score = (int((e > 1).sum()), int(e.max()))
                    if best is None or score < best[0]:
                        best = (score, pi, e)
                    continue

                def err(b):
                    m = simulate(P, int(key), int(vel), b, int(hold), t, ov, offs)
                    return int(np.abs(v - m).sum()), m
                try:
                    bb = min(range(b0 - 64, 0x10000, 1024), key=lambda b: err(b)[0])
                    bb = min(range(bb - 1024, bb + 1025, 64), key=lambda b: err(b)[0])
                    bb = min(range(bb - 64, bb + 65, 4), key=lambda b: err(b)[0])
                    bb = min(range(bb - 4, bb + 5), key=lambda b: err(b)[0])
                    m = err(bb)[1]
                except NotImplementedError:
                    continue
                e = np.abs(v - m)
                score = (int((e > 1).sum()), int(e.max()))
                if best is None or score < best[0]:
                    best = (score, pi, e)
            if best is None:
                continue
            (bad, worst), pi, e = best
            res.append((int(key), int(vel), vo, pi, bad, len(e), worst))
            if verbose and bad:
                print(f'  鍵 {key} v {vel} ボイス {vo} パーシャル {pi}: 差>1 {bad}/{len(e)} 最大 {worst} 最初 {int(np.argmax(e > 1))}')
    tot = sum(r[5] for r in res)
    bad = sum(r[4] for r in res)
    return info, tot, bad, max([r[6] for r in res] or [0]), res


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    verbose = '--verbose' in sys.argv
    offs = (0, 0, 0)
    for a in sys.argv:
        if a.startswith('--offs='):
            offs = tuple(int(x) for x in a[7:].split(','))
    files = []
    for a in args:
        files += sorted(glob.glob(os.path.join(a, '*.npz'))) if os.path.isdir(a) else [a]
    T = B = 0
    for p in files:
        info, tot, bad, worst, res = check_file(p, verbose, offs)
        T += tot
        B += bad
        print(f'{os.path.basename(p):22s} {info["name"]:14s} 刻み {tot:6d} 差>1 {bad:6d} 最大 {worst}', flush=True)
    print(f'全体: {T} 刻み中 {T - B} が差 1 以内 ({100 * (T - B) / max(T, 1):.2f} %)')


if __name__ == '__main__':
    main()
