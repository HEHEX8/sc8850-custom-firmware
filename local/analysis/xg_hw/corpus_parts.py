#!/usr/bin/env python3
"""XG の SMF の束 (ユーザーのサンプル local/songs/YamahaCurrent、元は ~/Downloads) で、パートを 1 つずつ 2 台で鳴らして音色ごとの大きさの差を集める (第 112 回)。
part_levels.py を束向けに速くしたもの:
  - 曲ごとに、旋律のパートがいちばん多く鳴っている W 秒の区間を選ぶ (2 秒刻み)
  - 区間の前の設定は「最後の値」にまとめて区間の頭で送る (SysEx は全部、順に。CC0 / CC32 / PC と RPN / NRPN の CC は順に全部、ほかの CC と
    ピッチ・ベンドはチャンネルごとの最後の値だけ)
  - 全体 + パート 1 つずつを 1 本の SMF に続けて並べ、dual.run で 2 台を同時に 1 回で録る (頭は MARK で合わせる)
大きさは part_levels.level と同じ (100 ms ごとの RMS、最大の −40 dB より上の平均)。
使うパート: 区間に音が 4 つ以上、区間の中で音色を替えない、Bank MSB 0 (XG の通常の音色)、ドラムでない (ch10・MSB 127 / 126・パート・モード 08 nn 07 ≠ 0)。

    local/venv/bin/python local/analysis/xg_hw/corpus_parts.py scan              → results/corpus_scan.json (全曲の区間と音色)
    local/venv/bin/python local/analysis/xg_hw/corpus_parts.py meas [曲の数]     → results/corpus/<番号>.json (済んだ曲は飛ばす、音色の広がりの順)
"""
import glob
import json
import os
import sys
import zlib
import numpy as np

R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/local/analysis/xg_calib')
sys.path.insert(0, f'{R}/local/analysis/xg_hw')
import dual as D  # noqa: E402
import part_levels as P  # noqa: E402

ROOT = R + '/local/songs/YamahaCurrent'
SKIP_DIRS = ('SoundEffects',)
OUT = f'{R}/local/analysis/xg_hw/results'
W, MIN_NOTES, GAP, TAIL = 12.0, 4, 0.3, 1.0
SEQ_CC = {0, 32, 6, 38, 96, 97, 98, 99, 100, 101}


def song_id(path):
    return '%08x' % zlib.crc32(os.path.relpath(path, ROOT).encode())


def state_at(evs, start):
    """区間の頭の状態: [(メッセージ)] と、チャンネルごとの (MSB, LSB, PC, ドラム)"""
    sysex, seq, last, ch_st, drum_mode = [], [], {}, {}, {}
    for t, b in evs:
        if t >= start:
            break
        s = b[0]
        if s == 0xf0:
            if b[1:4] == bytes([0x43, 0x10, 0x4c]) or (b[1] == 0x43 and b[3] == 0x4c):
                if b[4] in (6, 7):
                    continue                            # 表示は送らない
                if b[4] == 8 and len(b) > 7 and b[6] == 7:
                    drum_mode[b[5]] = b[7]
                if b[4:7] == bytes([0, 0, 0x7e]):
                    drum_mode.clear()
                    ch_st.clear()
            sysex.append(b)
            continue
        k, ch = s & 0xf0, s & 15
        st = ch_st.setdefault(ch, [0, 0, 0])
        if k == 0xb0 and b[1] in SEQ_CC:
            seq.append(b)
            if b[1] == 0:
                st[0] = b[2]
            elif b[1] == 32:
                st[1] = b[2]
        elif k == 0xc0:
            seq.append(b)
            st[2] = b[1]
        elif k == 0xb0:
            last[(ch, 'cc', b[1])] = b
        elif k == 0xe0:
            last[(ch, 'pb')] = b
    msgs = sysex + seq + list(last.values())
    voices = {ch: (st[0], st[1], st[2], ch == 9 or st[0] in (126, 127) or drum_mode.get(ch, 0) != 0) for ch, st in ch_st.items()}
    for ch in range(16):
        voices.setdefault(ch, (0, 0, 0, ch == 9 or drum_mode.get(ch, 0) != 0))
    return msgs, voices


def scan_one(path):
    evs = P.timed(path)
    end = max(t for t, b in evs)
    best = None
    for s in np.arange(0, max(0.0, end - W) + 0.01, 2.0):
        msgs, voices = state_at(evs, s)
        cnt, pcs = {}, {}
        for t, b in evs:
            if t < s:
                continue
            if t >= s + W:
                break
            k, ch = b[0] & 0xf0, b[0] & 15
            if k == 0x90 and b[2] > 0:
                cnt[ch] = cnt.get(ch, 0) + 1
            elif k == 0xc0 or (k == 0xb0 and b[1] in (0, 32)):
                pcs[ch] = True
        parts = [ch for ch, n in cnt.items() if n >= MIN_NOTES and not pcs.get(ch) and not voices[ch][3] and voices[ch][0] == 0]
        if best is None or len(parts) > len(best[1]):
            best = (float(s), sorted(parts), voices)
    s, parts, voices = best
    disp = any(b[0] == 0xf0 and len(b) > 4 and b[1] == 0x43 and b[3] == 0x4c and b[4] in (6, 7) for t, b in evs)
    return dict(path=os.path.relpath(path, ROOT), start=s, end=round(end, 1), parts={str(ch): [voices[ch][1], voices[ch][2]] for ch in parts}, display=disp)


def events_for(info):
    evs = P.timed(os.path.join(ROOT, info['path']))     # path は曲の束 (ROOT) からの相対
    s = info['start']
    msgs, _ = state_at(evs, s)
    body = [(t - s, b) for t, b in evs if s <= t < s + W and not (b[0] == 0xf0 and len(b) > 4 and b[1] == 0x43 and b[4] in (6, 7))]
    segs = ['all'] + [int(c) for c in info['parts']]
    ev, t0, spans = [], 0.0, []
    for seg in segs:
        ev += [(t0 + 0.002 * c, bytes([0xb0 | c, 120, 0])) for c in range(16)] + [(t0 + 0.04 + 0.002 * c, bytes([0xb0 | c, 121, 0])) for c in range(16)]
        t = t0 + 0.1
        for m in msgs:
            ev.append((t, m))
            t += 0.25 if m[:2] == b'\xf0\x43' and len(m) > 6 and m[4:7] == bytes([0, 0, 0x7e]) else (0.02 if m[0] == 0xf0 else 0.004)
        b0 = t + 0.2
        for tt, m in body:
            if seg != 'all' and m[0] & 0xf0 in (0x80, 0x90) and (m[0] & 15) != seg:
                continue
            ev.append((b0 + tt, m))
        spans.append((str(seg), b0, b0 + W))
        t0 = b0 + W + TAIL
    return ev, spans, t0


def level(a, s, e):
    x = a[int(s * 32000):int(e * 32000)].mean(1)
    n = len(x) // 3200
    if n < 3:
        return float('nan')
    en = 10 * np.log10(np.mean(x[:n * 3200].reshape(n, 3200) ** 2, 1) + 1e-20)
    en = en[en > en.max() - 40]
    return float(10 * np.log10(np.mean(10 ** (en / 10))))


if __name__ == '__main__':
    CD = f"{OUT}/{os.environ.get('CORPUS_DIR', 'corpus')}"       # CORPUS_DIR=corpus_b0138: 確かめの測り直しを別のフォルダーへ
    os.makedirs(CD, exist_ok=True)
    if sys.argv[1] == 'scan':
        files = sorted(f for f in glob.glob(f'{ROOT}/*/*.mid') if os.path.basename(os.path.dirname(f)) not in SKIP_DIRS)
        out = {}
        for f in files:
            try:
                out[song_id(f)] = scan_one(f)
            except Exception as e:                      # 壊れた SMF は飛ばす
                print('飛ばす', f, e)
        json.dump(out, open(f'{OUT}/corpus_scan.json', 'w'), indent=1, ensure_ascii=False)
        vs = {tuple(v) for i in out.values() for v in i['parts'].values()}
        print(f'曲 {len(out)}、使えるパート {sum(len(i["parts"]) for i in out.values())}、音色 {len(vs)}、表示のある曲 {sum(i["display"] for i in out.values())}')
    else:
        scan = json.load(open(f'{OUT}/corpus_scan.json'))
        n = int(sys.argv[2]) if len(sys.argv) > 2 else len(scan)
        # 音色の広がりの順: まだ測っていない音色をいちばん多く足す曲から
        seen = set()
        for f in glob.glob(f'{CD}/*.json'):
            seen |= {tuple(v['voice']) for k, v in json.load(open(f))['parts'].items() if k != 'all'}
        only = os.environ.get('SONGS')                                 # SONGS=番号,番号: その曲だけ
        todo = [k for k in scan if not os.path.exists(f'{CD}/{k}.json') and scan[k]['parts'] and (not only or k in only.split(','))]
        order = []
        while todo and len(order) < n:
            k = max(todo, key=lambda k: (len({tuple(v) for v in scan[k]['parts'].values()} - seen), len(scan[k]['parts'])))
            todo.remove(k)
            order.append(k)
            seen |= {tuple(v) for v in scan[k]['parts'].values()}
        for k in order:
            info = scan[k]
            ev, spans, total = events_for(info)
            r = D.run(f'corpus_{k}', ev, total + 0.5, setup_wait=1.0)
            res = {}
            for seg, s, e in spans:
                res[seg] = dict(voice=info['parts'].get(seg), **{d: level(r[d], s + 0.3, e) for d in r})
            json.dump(dict(path=info['path'], start=info['start'], parts=res), open(f'{CD}/{k}.json', 'w'), indent=1, ensure_ascii=False)
            for d in ('mu', 'sc'):                                      # 録音は大きい (1 曲 100 MB 前後) ので消す
                try:
                    os.remove(f'{D.OUT}/corpus_{k}_{d}.wav')
                except OSError:
                    pass
            off = res['all']['sc'] - res['all']['mu']
            print(k, os.path.basename(info['path']), f'全体 {off:+.1f}', ' '.join(f'ch{int(c) + 1}:{v["sc"] - v["mu"] - off:+.1f}' for c, v in res.items() if c != 'all'), flush=True)
