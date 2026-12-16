#!/usr/bin/env python3
"""遅い音色の CC7 の倍率を実機の 2 台で閉ループで直す (第 112 回)。slow_fit.py はエミュの 8850 と、遅い音色だけの差の中央値で決めたので、
速い音色 (主の表で合わせた) との釣り合いがずれた (BAN2 の Strings が約 2 dB 大きい)。
刺激は slow_levels.py と同じ (C4、強さ 100、2.0 秒、CC7 100)。大きさは音全体 (0.05〜2.0 秒) のエネルギー。
遅い音色に、速い音色の基準 ANCHORS 個を混ぜて同じ刺激で測り、基準の 2 台の差の中央値を除いた残りで、遅い音色の倍率を直す。

    local/venv/bin/python slow_hw.py meas [個数]     → results/slow_hw_<版>.json (追記、版は環境変数 TAG、既定 now)
    local/venv/bin/python slow_hw.py fit 結果.json   → local/definitions/xg_cc7_scale.json の遅い音色を直す
"""
import json
import os
import sys
import zlib
import numpy as np
import dual as D
import slow_levels as S
import voice_levels as V

ANCHORS = 60
BATCH = 30


def voices():
    slow = S.slow_voices()
    keys = {f"{v['msb']} {v['lsb']} {v['program']}" for v in slow}
    fast = [v for v in V.VOICES if f"{v['msb']} {v['lsb']} {v['program']}" not in keys]
    anchors = fast[::max(1, len(fast) // ANCHORS)][:ANCHORS]
    return [dict(v, slow=True) for v in slow] + [dict(v, slow=False) for v in anchors]


def level(a, t):
    s, e = int((0.42 + t + 0.15) * 32000), int((0.42 + t + 2.1) * 32000)
    return float(10 * np.log10(np.mean(np.sum(a[s:e] ** 2, 1)) + 1e-20))


def key(v):
    return f"{v['msb']} {v['lsb']} {v['program']}"


if __name__ == '__main__':
    if sys.argv[1] == 'meas':
        path = f"results/slow_hw_{os.environ.get('TAG', 'now')}.json"
        out = json.load(open(path)) if os.path.exists(path) else {}
        vs = [v for v in voices() if key(v) not in out]
        if len(sys.argv) > 2:
            vs = vs[:int(sys.argv[2])]
        # 遅い音色と基準を混ぜて並べる (時間による揺れが片方に偏らないように)
        vs = sorted(vs, key=lambda v: zlib.crc32(key(v).encode()))
        for b in range(0, len(vs), BATCH):
            part = vs[b:b + BATCH]
            r = D.run(f'slowhw_{b}', S.events(part), len(part) * S.SLOT + 0.5, setup_wait=2.0)
            for k, v in enumerate(part):
                out[key(v)] = dict(name=v['name'], slow=v['slow'], **{d: level(r[d], k * S.SLOT) for d in r})
            json.dump(out, open(path, 'w'), indent=1, ensure_ascii=False)
            print(b, len(out), flush=True)
    else:
        res = json.load(open(sys.argv[2]))
        ok = {k: v for k, v in res.items() if v['mu'] > -75 and v['sc'] > -90}
        off = float(np.median([v['sc'] - v['mu'] for v in ok.values() if not v['slow']]))
        tab = json.load(open('../../definitions/xg_cc7_scale.json'))
        r_all, changed = [], 0
        for k, v in ok.items():
            if not v['slow']:
                continue
            msb, lsb, prog = (int(x) for x in k.split())
            tk = f'{lsb} {prog - 1}'
            r = v['sc'] - v['mu'] - off
            r_all.append(r)
            cur = tab['scale'].get(tk, 128)
            if abs(r) >= 1.0:
                new = max(1, min(255, int(round(cur * 10 ** (-r / 40)))))
                if new == 128:
                    tab['scale'].pop(tk, None)
                else:
                    tab['scale'][tk] = new
                changed += 1
        a = np.abs(np.array(r_all))
        print(f'基準 {sum(1 for v in ok.values() if not v["slow"])}、2 台の差の中央値 {off:+.2f} dB。遅い音色 {len(r_all)}、残りのずれ |x| 中央 {np.median(a):.2f} dB、'
              f'1 dB 以上 {int(np.sum(a >= 1))}、直した {changed}')
        tab['about'] += ' / 遅い音色は実機の 2 台で閉ループ (slow_hw.py、速い音色の基準で釣り合いを取る)'
        json.dump(tab, open('../../definitions/xg_cc7_scale.json', 'w'), indent=1)
