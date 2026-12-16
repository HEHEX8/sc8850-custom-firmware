#!/usr/bin/env python3
"""XG モードの NRPN の効き方を MU1000 と 8850 で比べる (第 112 回、Build 0135 から 8850 の XG モードで NRPN が効く)。
試しごとに XG On で初期化し、NRPN を送ってから 1 音。旋律は ch1 の Saw Lead (PC 82 = 0 始まりで 81)、C4 を 0.6 秒。ドラムは ch10 のスネア (鍵 38)。
物差し (左右の合計): 大きさ (音の頭 0.05〜0.35 秒)、重心 (同じ区間)、山の時刻、離してからの余韻 (−30 dB まで)、ドラムは山から −30 dB までの減衰。

    local/venv/bin/python nrpn_hw.py [名前]      → results/nrpn_hw.json
"""
import json
import sys
import numpy as np
import dual as D

SLOT = 3.0
SR = 32000
CASES = [('旋律 なし', 0, None), ('旋律 01 20 カットオフ 32', 0, (1, 0x20, 32)), ('旋律 01 20 カットオフ 96', 0, (1, 0x20, 96)),
         ('旋律 01 21 レゾナンス 127', 0, (1, 0x21, 127)), ('旋律 01 63 アタック 96', 0, (1, 0x63, 96)), ('旋律 01 64 ディケイ 32', 0, (1, 0x64, 32)),
         ('旋律 01 66 リリース 96', 0, (1, 0x66, 96)), ('旋律 01 66 リリース 32', 0, (1, 0x66, 32)),
         ('ドラム なし', 1, None), ('ドラム 14 カットオフ 32', 1, (0x14, 38, 32)), ('ドラム 15 レゾナンス 127', 1, (0x15, 38, 127)),
         ('ドラム 16 アタック 96', 1, (0x16, 38, 96)), ('ドラム 17 ディケイ 32', 1, (0x17, 38, 32)), ('ドラム 18 ピッチ +4', 1, (0x18, 38, 68)),
         ('ドラム 1A レベル 64', 1, (0x1a, 38, 64)), ('ドラム 1C パン 32', 1, (0x1c, 38, 32)),
         ('マスター 64 (旋律)', 0, 'master')]


def events():
    ev = []
    for k, (name, drum, n) in enumerate(CASES):
        t = k * SLOT
        # XG On のあとは 0.5 秒あける (すぐのプログラム・チェンジは初期化の途中で落ちることがあった)
        ev += [(t, D.XG_ON), (t + 0.5, bytes.fromhex('b0 5b 00')), (t + 0.51, bytes.fromhex('b0 5d 00')), (t + 0.52, bytes.fromhex('b0 5e 00')),
               (t + 0.53, bytes.fromhex('b9 5b 00')), (t + 0.54, bytes.fromhex('b9 5d 00')), (t + 0.55, bytes.fromhex('b9 5e 00')), (t + 0.56, bytes.fromhex('c0 51'))]
        if n == 'master':
            ev.append((t + 0.65, bytes.fromhex('f0 7f 7f 04 01 00 40 f7')))
        elif n:
            ch = 0xb9 if drum else 0xb0
            ev += [(t + 0.65, bytes([ch, 0x63, n[0]])), (t + 0.66, bytes([ch, 0x62, n[1]])), (t + 0.67, bytes([ch, 0x06, n[2]]))]
        on = t + 0.9
        if drum:
            ev += [(on, bytes.fromhex('99 26 64')), (on + 0.1, bytes.fromhex('89 26 00'))]
        else:
            ev += [(on, bytes.fromhex('90 3c 64')), (on + 0.6, bytes.fromhex('80 3c 00'))]
        ev.append((t + SLOT - 0.05, bytes.fromhex('b0 78 00')))
    return ev


def stats(a, t, drum):
    # 音の立ち上がりを探す (録音の頭から刺激の 0 秒までの差は道具によって 0.35〜0.42 秒なので決め打ちしない)
    s0 = int((0.2 + t + 0.9) * SR)
    w = np.sum(a[s0:s0 + int(0.5 * SR)] ** 2, 1)
    w = np.convolve(w, np.ones(32) / 32, 'same')
    on = (s0 + int(np.argmax(w > w.max() * 1e-3))) / SR
    y = a[int(on * SR):int((on + 1.9) * SR)]
    m = y.mean(1)
    head = m[int(0.05 * SR):int(0.35 * SR)]
    sp = np.abs(np.fft.rfft(head * np.hanning(len(head))))
    f = np.fft.rfftfreq(len(head), 1 / SR)
    env = 10 * np.log10(np.convolve(np.sum(y ** 2, 1), np.ones(160) / 160, 'same') + 1e-20)
    pk = int(np.argmax(env[:int(0.6 * SR)]))
    r = dict(level=float(10 * np.log10(np.mean(np.sum(y[int(0.05 * SR):int(0.35 * SR)] ** 2, 1)) + 1e-20)), centroid=float(np.sum(f * sp) / np.sum(sp)),
             peak_ms=pk / SR * 1000, pan=float(10 * np.log10(np.sum(y[:, 0] ** 2) / (np.sum(y[:, 1] ** 2) + 1e-20))))
    start = pk if drum else int(0.6 * SR)
    ref = env[pk] if drum else env[int(0.58 * SR)]
    below = np.nonzero(env[start:] < ref - 30)[0]
    r['tail_ms'] = float(below[0] / SR * 1000) if len(below) else 1300.0
    return r


if __name__ == '__main__':
    name = sys.argv[1] if len(sys.argv) > 1 else 'nrpn'
    r = D.run(name, events(), len(CASES) * SLOT + 0.5, setup_wait=1.5)
    out = {}
    for k, (n, drum, _) in enumerate(CASES):
        out[n] = {d: stats(r[d], k * SLOT, drum) for d in r}
    json.dump(out, open('results/nrpn_hw.json', 'w'), indent=1, ensure_ascii=False)
    base = {0: out['旋律 なし'], 1: out['ドラム なし']}
    print('試し                       大きさ (なしとの差) MU / 8850   重心 Hz MU / 8850   山 ms MU / 8850   余韻・減衰 ms MU / 8850   左右 dB MU / 8850')
    for n, drum, _ in CASES:
        o, b = out[n], base[drum]
        print(f'{n:24s}', '  '.join(f'{o["mu"][q] - (b["mu"][q] if q == "level" else 0):7.1f} {o["sc"][q] - (b["sc"][q] if q == "level" else 0):7.1f}'
                                   for q in ('level', 'centroid', 'peak_ms', 'tail_ms', 'pan')))
