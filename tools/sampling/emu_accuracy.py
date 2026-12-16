#!/usr/bin/env python3
"""エミュの精度を実機テイクで測る。同じ計画で録ったテイクの組を 1 音ずつ比べ、音色ごと・全体でまとめる。

    local/venv/bin/python tools/sampling/emu_accuracy.py run  <実機の根> <比べる根> -o 出力.jsonl [-j 4] [--orig]
    local/venv/bin/python tools/sampling/emu_accuracy.py summary 出力.jsonl [出力2.jsonl ...]

--orig: 比べる根を使わず、実機の差し替え前テイク (*.wav.orig) と今のテイクを比べる (実機どうしのばらつきの床)。

1 音ごとの指標 (左右は別々に、発音の頭を 1 サンプル単位で合わせる。±4 サンプルで残差が最小のずれを採る):
- null_2ms / null_50ms / null_1s: 0-2 ms、0-50 ms、50 ms-1 s の残差 (実機の RMS に対する dB)。波形まで一致すれば深く下がる
- lvl_attack: 0-50 ms の音量差 (比べる側 − 実機、dB)
- env_med / env_p90: 20 ms ごとの音量曲線の差 (実機のピーク −60 dB 以上の区間、離鍵まで)。絶対値の中央値・90 パーセンタイル (dB)
- rel_med: 離鍵後の音量曲線の差 (同じく、実機のピーク −60 dB まで)
- tail_ms: 実機のピーク −60 dB を下回る時刻の差 (離鍵からの ms、比べる側 − 実機)
- spec: 頭 8192 サンプルの 1/3 オクターブの形の差 (平均を除いた RMS、dB)
"""
import argparse
import glob
import json
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from scipy.io import wavfile

SR = 32000
BLK = int(0.02 * SR)


def rd(p):
    """24 ビットの WAV を 2^23 を 1 とする float の (フレーム, 2) で読む。"""
    with open(p, 'rb') as f:
        _, x = wavfile.read(f)
    x = x.astype(np.float64)
    if x.ndim == 1:
        x = x[:, None]
    # scipy は 24 ビットを 32 ビットの上詰めで返す
    return x / 2 ** 31 if np.abs(x).max() > 2 ** 24 else x / 2 ** 23


def onset(x):
    i = np.flatnonzero(np.abs(x) > 0)
    return int(i[0]) if len(i) else 0


def rms_db(x):
    return 10 * np.log10(np.mean(x ** 2) + 1e-30)


def env(x):
    m = len(x) // BLK
    return 10 * np.log10((x[:m * BLK] ** 2).reshape(m, BLK).mean(1) + 1e-30)


def bands(x):
    m = x[:8192]
    if len(m) < 8192:
        m = np.pad(m, (0, 8192 - len(m)))
    p = np.abs(np.fft.rfft(m * np.hanning(8192))) ** 2
    f = np.fft.rfftfreq(8192, 1 / SR)
    return np.array([10 * np.log10(p[(f >= 63 * 2 ** (b / 3 - 1 / 6)) & (f < 63 * 2 ** (b / 3 + 1 / 6))].sum() + 1e-30)
                     for b in range(24)])


def null(h, e, a, b):
    hh, ee = h[a:b], e[a:b]
    n = min(len(hh), len(ee))
    if n < 8 or not np.any(hh[:n]):
        return None
    return float(10 * np.log10(np.mean((hh[:n] - ee[:n]) ** 2) / np.mean(hh[:n] ** 2) + 1e-12))


def compare_ch(h, e, hold_h, hold_e):
    """1 チャンネルの比較。h: 実機、e: 比べる側 (どちらも生のテイク)。"""
    if not np.any(h) or not np.any(e):
        return None
    oh, oe = onset(h), onset(e)
    # 発音の頭の ±4 サンプルで 50 ms の残差が最小になるずれ
    best, lag = None, 0
    for d in range(-4, 5):
        s = oe + d
        if s < 0:
            continue
        r = null(h[oh:], e[s:], 0, 1600)
        if r is not None and (best is None or r < best):
            best, lag = r, d
    H, E = h[oh:], e[max(0, oe + lag):]
    out = {'null_2ms': null(H, E, 0, 64), 'null_50ms': best, 'null_1s': null(H, E, 1600, SR),
           'lvl_attack': float(rms_db(E[:1600]) - rms_db(H[:1600]))}
    # 音量曲線 (20 ms)。離鍵までと離鍵後に分ける。保持は各テイクの値 (テイクの頭からの秒)
    eh, ee = env(H), env(E)
    peak = eh.max()
    on_h, on_e = oh / SR, oe / SR
    kh = int((hold_h - on_h) / 0.02) if hold_h else len(eh)
    ke = int((hold_e - on_e) / 0.02) if hold_e else len(ee)
    k = max(0, min(kh, ke, len(eh), len(ee)))
    sel = eh[:k] > peak - 60
    if sel.sum() >= 2:
        d = np.abs(ee[:k][sel] - eh[:k][sel])
        out['env_med'], out['env_p90'] = float(np.median(d)), float(np.percentile(d, 90))
    # 離鍵後: それぞれの離鍵の点から
    rh, re_ = eh[kh:], ee[ke:]
    n = min(len(rh), len(re_))
    if n >= 2:
        sel = rh[:n] > peak - 60
        if sel.sum() >= 2:
            out['rel_med'] = float(np.median(np.abs(re_[:n][sel] - rh[:n][sel])))

    def fall(x, k0):
        y = x[k0:]
        i = np.flatnonzero(y > peak - 60)
        return (i[-1] + 1) * 20.0 if len(i) else 0.0
    if hold_h and hold_e:
        out['tail_ms'] = float(fall(ee, ke) - fall(eh, kh))
    bh, be = bands(H), bands(E)
    ok = (bh > bh.max() - 50) | (be > be.max() - 50)
    dd = (be - bh)[ok]
    out['spec'] = float(np.sqrt(((dd - dd.mean()) ** 2).mean()))
    return out


def holds_of(tone_dir):
    """ファイル名 → 保持 (s)。テイクの横の JSON が優先、なければ tone.json の値 (ドラムは tone.json)。"""
    t = json.load(open(os.path.join(tone_dir, 'tone.json')))
    out = {}
    for layer in t.get('layers', []):
        for z in layer['zones']:
            out[z['file']] = z.get('hold', t['hold'])
    for k in t.get('keys', []):
        for n in k.get('notes', []):
            out[n['file']] = n.get('hold', t['hold'])
    for f in list(out):
        side = os.path.join(tone_dir, f[:-4] + '.json')
        if os.path.exists(side):
            try:
                out[f] = json.load(open(side)).get('hold', out[f])
            except Exception:
                pass
    return t, out


def do_tone(args):
    hw_dir, other_dir, use_orig = args
    try:
        t, hh = holds_of(hw_dir)
        he = hh if use_orig else holds_of(other_dir)[1]
    except Exception as ex:
        return [{'tone': os.path.basename(hw_dir), 'error': str(ex)}]
    rows = []
    for f, hold in sorted(hh.items()):
        ph = os.path.join(hw_dir, f)
        pe = ph + '.orig' if use_orig else os.path.join(other_dir, f)
        if not (os.path.exists(ph) and os.path.exists(pe)) or f not in he:
            continue
        try:
            h, e = rd(ph), rd(pe)
        except Exception as ex:
            rows.append({'tone': os.path.basename(hw_dir), 'file': f, 'error': str(ex)})
            continue
        # 保持はテイクの頭からの秒に直す (テイクは発音の前に無音を含む: 発音の頭 + 保持)
        r = {'tone': os.path.basename(hw_dir), 'name': t.get('name'), 'drum': bool(t.get('drum')), 'file': f}
        chs = []
        for c in range(min(h.shape[1], e.shape[1])):
            oh, oe = onset(h[:, c]), onset(e[:, c])
            x = compare_ch(h[:, c], e[:, c], oh / SR + hold if hold else None, oe / SR + he[f] if he[f] else None)
            if x:
                chs.append(x)
        if not chs:
            continue
        for k in chs[0]:
            v = [x[k] for x in chs if x.get(k) is not None]
            if v:
                # 左右で悪い方 (null と差は大きい方)
                r[k] = max(v) if k != 'lvl_attack' else float(np.mean(v))
        rows.append(r)
    return rows


def cmd_run(a):
    tones = sorted(os.path.dirname(p) for p in glob.glob(os.path.join(a.hw, '*', 'tone.json')))
    jobs = []
    for d in tones:
        o = os.path.join(a.other, os.path.basename(d)) if a.other else None
        if a.orig:
            if glob.glob(os.path.join(d, '*.wav.orig')):
                jobs.append((d, None, True))
        elif os.path.exists(os.path.join(o, 'tone.json')):
            jobs.append((d, o, False))
    n = 0
    with open(a.o, 'w') as f, ProcessPoolExecutor(a.j) as ex:
        for rows in ex.map(do_tone, jobs, chunksize=2):
            for r in rows:
                f.write(json.dumps(r) + '\n')
            n += 1
            if n % 100 == 0:
                print(f'{n}/{len(jobs)}', flush=True)
    print(f'{len(jobs)} 音色', flush=True)


KEYS = [('null_2ms', '残差 0-2ms'), ('null_50ms', '残差 0-50ms'), ('null_1s', '残差 50ms-1s'),
        ('lvl_attack', '頭の音量差'), ('env_med', '曲線差 中央'), ('env_p90', '曲線差 p90'),
        ('rel_med', '離鍵後の曲線差'), ('tail_ms', '余韻の長さの差 ms'), ('spec', 'スペクトル形')]


def load_rows(p, keep=None):
    rows = [json.loads(l) for l in open(p) if '"error"' not in l]
    return [r for r in rows if keep is None or (r['tone'], r['file']) in keep]


def cmd_summary(a):
    keep = None
    if a.subset:
        # 全ファイルに共通する (音色, テイク) だけで比べる
        sets = [{(r['tone'], r['file']) for r in load_rows(p)} for p in a.files]
        keep = set.intersection(*sets)
        print(f'共通のテイク {len(keep)} 本で比べる')
    for p in a.files:
        rows = load_rows(p, keep)
        for part, sel in (('全体', lambda r: True), ('旋律', lambda r: not r['drum']), ('ドラム', lambda r: r['drum'])):
            rs = [r for r in rows if sel(r)]
            if not rs:
                continue
            cells = []
            for k, _ in KEYS:
                v = np.array([r[k] for r in rs if r.get(k) is not None])
                if k == 'tail_ms':
                    cells.append(f'{np.median(v):+.0f} (|p90| {np.percentile(np.abs(v), 90):.0f})' if len(v) else '-')
                elif k == 'lvl_attack':
                    cells.append(f'{np.median(v):+.2f} (|p90| {np.percentile(np.abs(v), 90):.2f})' if len(v) else '-')
                else:
                    cells.append(f'{np.median(v):.2f} (p90 {np.percentile(v, 90):.1f})' if len(v) else '-')
            print(f'{os.path.basename(p)[:10]} {part:3s} n={len(rs):5d}')
            print('    ' + ' | '.join(f'{lab}: {c}' for (_, lab), c in zip(KEYS, cells)))
        if a.worst:
            # 音色ごとの中央値で悪い順
            by = {}
            for r in rows:
                by.setdefault((r['tone'], r.get('name')), []).append(r)
            for k in a.worst.split(','):
                sc = []
                for (tone, name), rs in by.items():
                    v = [abs(r[k]) for r in rs if r.get(k) is not None]
                    if v:
                        sc.append((float(np.median(v)), tone, name, len(v)))
                sc.sort(reverse=True)
                print(f'  悪い音色 ({k}、音色内の中央値の絶対値):')
                for m, tone, name, n in sc[:a.n]:
                    print(f'    {tone} {str(name)[:14]:14s} {m:8.2f}  ({n} 本)')


def main():
    ap = argparse.ArgumentParser()
    sp = ap.add_subparsers(dest='cmd', required=True)
    r = sp.add_parser('run')
    r.add_argument('hw')
    r.add_argument('other', nargs='?')
    r.add_argument('-o', required=True)
    r.add_argument('-j', type=int, default=4)
    r.add_argument('--orig', action='store_true')
    s = sp.add_parser('summary')
    s.add_argument('files', nargs='+')
    s.add_argument('--subset', action='store_true', help='全ファイルに共通するテイクだけ')
    s.add_argument('--worst', help='悪い音色を挙げる指標 (カンマ区切り、例: env_p90,spec)')
    s.add_argument('-n', type=int, default=15)
    a = ap.parse_args()
    cmd_run(a) if a.cmd == 'run' else cmd_summary(a)


if __name__ == '__main__':
    sys.exit(main())
