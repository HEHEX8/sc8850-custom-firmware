#!/usr/bin/env python3
"""曲の SMF に液晶の動画 (連番の白黒画像) を混ぜる。映像の量はコマごとに曲の重さで決める (改造ファームの 21 / 22、本体はそのまま)。

    <mido と PIL のある venv>/bin/python tools/custom/sc8850_bitmap_mux.py --smf SONG.mid --frames DIR --out OUT.mid
        [--start 秒 (既定: 最初の発音)] [--fps 30] [--cap-ms 8] [--min-ms 2] [--port 0]
        [--mode atomic | limited | full] [--every k]

考え方 (local/analysis/bitmap_compress/README.md):
  - 本体の受信は全ポートで 1 本の列で、表示の SysEx の受信 (約 29 µs / バイト) と行の復号 (約 73 µs / 行) は発音と同じ CPU を使う。
  - **1 コマは丸ごと出すか、飛ばすか** (--mode atomic、既定)。コマ k (時刻 start + k / fps) の前後半コマの曲の費用
    (ノート・オン 1.5 ms、ノート・オフ 0.3 ms、他のチャンネル・メッセージ 0.16 ms、SysEx 0.03 ms / バイト) を cap-ms から引いた残り
    (最低 min-ms) を貯め (credit コマ分まで)、次に出すコマの通の費用に届いたら送る。重い所だけ自動でコマが落ちる。
  - **1 コマは 1 通に収める** (--maxdata 400)。21 は MAIN に描き直しを頼むだけで、MAIN は優先度が低く発音が多いと 50〜100 ms 待たされる。
    その間に次の通 (22 も) が復号されると、液晶に 2 つのコマが混ざって描かれる (エミュで 22 に分けた版は液晶の 11 %、1 通なら約 1 %)。
    行を少しずつ送る --mode limited は横すじ (古い行の残り) が出る。
  - 送る時刻は枠の中でノート・オンの一番少ない所。何も変わらないコマは送らない。3 秒送らなかったら空の 21 で表示を続ける。
  - --mode full: 比べる相手 (今の送り方)。全コマを上限なしで、コマの時刻に送る。--every k: k コマに 1 コマ (今の間引き)。
"""
import argparse
import bisect
import os
import sys
from pathlib import Path

import mido
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sc8850_bitmapfx as FX  # noqa: E402

US_BYTE, US_ROW = 86.0 / 3, 73.0          # 受信 1 バイト (第 63 回: 1 パケット 86 µs)、復号 1 行 (第 64 回の 4.7 ms / 64 行)
# --fw 157: 復号は MAIN の周期の処理 (発音の経路の外) なので数えない。受信の側は輪への写し (約 1 µs / バイト) が増えるだけ
FW_COST = {156: (86.0 / 3, 73.0), 157: (86.0 / 3 + 1.0, 0.0)}
COST = {'on': 1.5, 'off': 0.3, 'ch': 0.16, 'sx': 0.03}


def song_events(mid):
    """[(秒, 費用 ms, ノート・オンか)] と、tick → 秒 / 秒 → tick の写像。"""
    tpb = mid.ticks_per_beat
    tempo_pts = []                          # (tick, 秒, テンポ µs)
    evs, raw = [], []
    for tr in mid.tracks:
        t = 0
        for m in tr:
            t += m.time
            if m.type == 'set_tempo':
                raw.append((t, m.tempo))
    raw.sort()
    sec, last_t, tempo = 0.0, 0, 500000
    tempo_pts.append((0, 0.0, tempo))
    for t, tp in raw:
        sec += (t - last_t) * tempo / tpb / 1e6
        last_t, tempo = t, tp
        tempo_pts.append((t, sec, tempo))

    def t2s(t):
        i = bisect.bisect_right([p[0] for p in tempo_pts], t) - 1
        t0, s0, tp = tempo_pts[i]
        return s0 + (t - t0) * tp / tpb / 1e6

    def s2t(s):
        i = bisect.bisect_right([p[1] for p in tempo_pts], s) - 1
        t0, s0, tp = tempo_pts[i]
        return t0 + round((s - s0) * 1e6 * tpb / tp)

    for tr in mid.tracks:
        t = 0
        for m in tr:
            t += m.time
            if m.is_meta:
                continue
            s = t2s(t)
            if m.type == 'note_on' and m.velocity > 0:
                evs.append((s, COST['on'], True))
            elif m.type in ('note_on', 'note_off'):
                evs.append((s, COST['off'], False))
            elif m.type == 'sysex':
                evs.append((s, COST['sx'] * (len(m.data) + 2), False))
            else:
                evs.append((s, COST['ch'], False))
    evs.sort()
    return evs, t2s, s2t


def load_frames(d):
    fs = sorted(Path(d).glob('*.png'))
    return [FX.pack((~(np.asarray(Image.open(f).convert('L')) >= 128)).tolist()) for f in fs]


def msg_cost(buf, m):
    """1 通の受信と復号の見積もり (ms) と、通を当てた後のバッファ。"""
    nb = FX.apply(buf, m)
    rows = sum(nb[y * FX.ROW:(y + 1) * FX.ROW] != buf[y * FX.ROW:(y + 1) * FX.ROW] for y in range(FX.ROWS))
    return (len(m) * US_BYTE + rows * US_ROW) / 1000, nb


def atomic(a, frames, start, period, music_ms, ons, out, stats, shown):
    """1 コマを丸ごと出すか出さないか (maxdata が小さいと 22 に分けて流し込み、届ききったら 21 で出す。分けると液晶で混ざるので既定は 1 通)。
    出しかけのコマは最後まで送ってから、その時点の最新のコマへ進む (重い所だけ自動でコマが落ちる、横すじは出ない)。
    各コマの枠 (前後半コマ) で使ってよい量 = max(min-ms, cap-ms - 曲の費用)、使い残しは credit コマ分まで持ち越す。"""
    hidden = frames[0]                        # 本体のバッファ (22 で書き進めた分を含む)
    vis, vis_k = frames[0], 0                 # 画面に出ている絵とそのコマ番号
    target, target_k = None, 0
    credit, last_sent = 0.0, start - 0.2
    for k in range(1, len(frames)):
        t = start + k * period
        mus = music_ms(t - period / 2, t + period / 2)
        allow = max(a.min_ms, a.cap_ms - mus)
        credit = min(credit + allow, a.credit * a.cap_ms)
        if target is None and frames[k] != vis:
            target, target_k = frames[k], k
        sent, used = [], 0.0
        cursor = max(t - period / 2, out[-1][0] + 0.001)    # 通の順は守る
        while target is not None:
            msgs = FX.frame_messages(hidden, target, a.device, maxdata=a.maxdata)
            c, nb = msg_cost(hidden, msgs[0])
            if c > credit and not (c > a.credit * a.cap_ms and credit >= a.credit * a.cap_ms):
                break                         # 次の枠へ (1 通が持ち越しの上限より重いときは満杯で送る)
            # 枠の中で、受信と復号の間にノート・オンが一番少ない所
            best = None
            for ms in range(0, int(period * 1000)):
                s = cursor + ms / 1000
                key = (ons(s, s + c / 1000 + 0.002), ms)
                if best is None or key < best[0]:
                    best = (key, s)
                if key[0] == 0:
                    break
            s = best[1]
            out.append((s, msgs[0]))
            sent.append(msgs[0])
            cursor = s + c / 1000
            credit -= c
            used += c
            hidden = nb
            if len(msgs) == 1:                # 21 を送った: 出た
                vis, vis_k, target = target, target_k, None
                last_sent = s
                if frames[k] != vis:          # 枠に残りがあれば最新のコマへ続ける
                    target, target_k = frames[k], k
        if not sent and t - last_sent > 3.0 and target is None:
            m = FX.frame_messages(hidden, hidden, a.device)[0]    # 空の 21: 表示を続ける
            out.append((t, m))
            last_sent = t
        if frames[k] == vis:
            vis_k = k                         # 同じ絵が続く間は遅れていない
        shown.append(vis)
        err = sum(bin(x ^ y).count('1') for x, y in zip(vis, frames[k]))
        stats.append((k, sum(len(m) for m in sent), used, mus, err, k - vis_k))
    return hidden


def video_ms(msgs):
    """表示の通の受信と復号の見積もり (ms)。復号の行数は通のビット列から数える代わりに、変わった行数の上限 64 で抑えた値。"""
    nb = sum(len(m) for m in msgs)
    return nb * US_BYTE / 1000


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--smf', required=True)
    ap.add_argument('--frames', required=True)
    ap.add_argument('--out', required=True)
    ap.add_argument('--start', type=float, help='最初のコマを出す時刻 (秒)。既定は最初のノート・オン')
    ap.add_argument('--fps', type=float, default=30)
    ap.add_argument('--cap-ms', type=float, default=8.0, help='1 コマの間に曲と映像で使ってよい CPU (ms)')
    ap.add_argument('--min-ms', type=float, default=2.0, help='曲が重くても映像に回す最低 (ms)')
    ap.add_argument('--jitter', type=int, default=0)
    ap.add_argument('--preview', help='本体に映るはずの絵 (左) と元の画像 (右) を並べた mp4 (ffmpeg)')
    ap.add_argument('--port', type=int, default=0)
    ap.add_argument('--device', type=lambda s: int(s, 0), default=0x10)
    ap.add_argument('--mode', choices=['atomic', 'limited', 'full'], default='atomic')
    ap.add_argument('--maxdata', type=int, default=400, help='1 通のデータの最大バイト。1 コマを 1 通に収める (分けると混ざる、下の説明)')
    ap.add_argument('--credit', type=float, default=2.0, help='atomic: 使わなかった分を何コマ分まで持ち越すか')
    ap.add_argument('--every', type=int, default=1)
    ap.add_argument('--fw', type=int, choices=sorted(FW_COST), default=156,
                    help='本体の版: 156 = 復号が受信の側 (発音を遅らせる)、157 = 復号が MAIN の周期の処理 (第 118 回)')
    a = ap.parse_args()
    global US_BYTE, US_ROW
    US_BYTE, US_ROW = FW_COST[a.fw]

    mid = mido.MidiFile(a.smf)
    evs, t2s, s2t = song_events(mid)
    ev_t = [e[0] for e in evs]
    cum = np.cumsum([0.0] + [e[1] for e in evs])
    on_t = [e[0] for e in evs if e[2]]
    start = a.start if a.start is not None else on_t[0]
    frames = load_frames(a.frames)
    period = 1 / a.fps

    def music_ms(t0, t1):
        return cum[bisect.bisect_left(ev_t, t1)] - cum[bisect.bisect_left(ev_t, t0)]

    def ons(t0, t1):
        return bisect.bisect_left(on_t, t1) - bisect.bisect_left(on_t, t0)

    out = []                                  # (秒, SysEx の全バイト)
    # 最初のコマは全部の行を、曲が始まる 0.2 秒前に (本体の中身は不明なので)
    mod = frames[0]
    for k, m in enumerate(FX.frame_messages(None, mod, a.device)):
        out.append((max(0.05, start - 0.2) + 0.002 * k, m))
    age = [0] * FX.ROWS
    last_sent = start - 0.2
    stats = []                                # (コマ, バイト, 映像の ms, 曲の ms, 崩れドット, 出ているコマの遅れ)
    shown = [mod]                             # コマごとの本体の絵 (--preview)
    if a.mode == 'atomic':
        mod = atomic(a, frames, start, period, music_ms, ons, out, stats, shown)
    for k in range(1, len(frames) if a.mode != 'atomic' else 0):
        if k % a.every:
            continue
        t = start + k * period
        new = frames[k]
        mus = music_ms(t - period / 2, t + period / 2)
        if a.mode == 'full':
            msgs, nxt = FX.frame_messages(mod, new, a.device), new
            send = t
        else:
            allow = max(a.min_ms, a.cap_ms - mus)
            msgs, nxt = FX.frame_messages_limited(
                mod, new, lambda nb, nr: nb * US_BYTE / 1000 + nr * US_ROW / 1000 <= allow,
                a.device, jitter=a.jitter, age=age)
            d = video_ms(msgs) / 1000 + 0.003
            best = None
            for ms in range(-12, 9):
                s = t + ms / 1000
                key = (ons(s, s + d), abs(ms))
                if best is None or key < best[0]:
                    best = (key, s)
            send = best[1]
        if not msgs and send - last_sent > 3.0:
            msgs = FX.frame_messages(mod, mod, a.device)          # 空の 21: 表示を続ける
        for i, m in enumerate(msgs):
            out.append((send + 0.001 * i, m))
        if msgs:
            last_sent = send
        mod = nxt
        shown.append(mod)
        err = sum(bin(x ^ y).count('1') for x, y in zip(mod, new))
        stats.append((k, sum(len(m) for m in msgs), video_ms(msgs), mus, err, 0))

    # 復号の模型で、送った通だけから本体のバッファが送り手の写しどおりになるか確かめる
    buf = bytes(FX.ROW * FX.ROWS)
    for _, m in out:
        buf = FX.apply(buf, m)
    assert buf == mod, '復号の模型と送り手の写しが合わない'

    tr = mido.MidiTrack()
    tr.append(mido.MetaMessage('track_name', name='LCD video', time=0))
    tr.append(mido.MetaMessage('midi_port', port=a.port, time=0))
    last = 0
    for s, m in sorted(out, key=lambda x: x[0]):
        tk = s2t(s)
        tr.append(mido.Message('sysex', data=list(m[1:-1]), time=max(0, tk - last)))
        last = max(last, tk)
    tr.append(mido.MetaMessage('end_of_track', time=0))
    mid.tracks.append(tr)
    mid.save(a.out)

    st = np.array(stats, dtype=float)
    by = st[:, 1]
    per_sec = np.convolve(by, np.ones(int(a.fps / a.every)), 'valid')
    tot_ms = st[:, 2] + st[:, 3]
    print(f'{a.out}: コマ {len(stats)}、通 {len(out)}、表示 {by.sum()/1024:.1f} kB')
    print(f'  1 コマ 平均 {by.mean():.1f} B / 最大 {by.max():.0f} B、1 秒窓の最大 {per_sec.max():.0f} B/s')
    print(f'  曲 + 映像の 1 コマの CPU (ms、{1000*period*a.every:.1f} ms 中) 平均 {tot_ms.mean():.1f} / 99% {np.percentile(tot_ms, 99):.1f} / 最大 {tot_ms.max():.1f}')
    print(f'  元の画像との差 (ドット) 平均 {st[:, 4].mean():.1f} / 99% {np.percentile(st[:, 4], 99):.0f} / 最大 {st[:, 4].max():.0f}、'
          f'差 0 のコマ {np.mean(st[:, 4] == 0)*100:.1f} %')
    if a.mode == 'atomic':
        lag = st[:, 5]
        print(f'  出ているコマの遅れ (コマ) 平均 {lag.mean():.2f} / 99% {np.percentile(lag, 99):.0f} / 最大 {lag.max():.0f}、'
              f'遅れ 0 のコマ {np.mean(lag == 0)*100:.1f} %、出したコマ {len(set((st[:, 0] - lag).astype(int)))} / {len(stats)}')
    np.save(Path(a.out).with_suffix('.stats.npy'), st)
    if a.preview:
        preview(a.preview, shown, frames[::a.every], a.fps / a.every)


def preview(path, shown, orig, fps):
    import subprocess
    w, h, z = FX.W, FX.ROWS, 4
    p = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'gray', '-s', f'{(2 * w + 4) * z}x{h * z}',
                          '-r', str(fps), '-i', '-', '-pix_fmt', 'yuv420p', '-c:v', 'libx264', '-crf', '18', path], stdin=subprocess.PIPE)
    for a_, b_ in zip(shown, orig):
        img = np.full((h, 2 * w + 4), 128, np.uint8)
        for x0, buf in ((0, a_), (w + 4, b_)):
            img[:, x0:x0 + w] = np.where(np.array([FX.row_dots(buf, y) for y in range(h)]), 30, 200)
        p.stdin.write(np.kron(img, np.ones((z, z), np.uint8)).tobytes())
    p.stdin.close()
    p.wait()


if __name__ == '__main__':
    main()
