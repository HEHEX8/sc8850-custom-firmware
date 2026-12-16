#!/usr/bin/env python3
"""実機: モードの切り替え (GS リセット / GM1 オン / GM2 オン / XG オン) の後、何 ms で次の音色の指定とノートが切れずに鳴るか。

8850SEQ の `seqtool waitbench sound reset` (GS リセットだけ) をモードごとに広げたもの。試しは 1 秒ごとで、どれも
「モードの命令 → d ms 後に音色の指定とノート」。鳴らすのはドラム (パート 10 のキック、62.5 ms) とメロディー (パート 1、300 ms)。
ドラムのキットとメロディーの音色はモードの流儀で選ぶ。
SMF を作って local/bin/smfplay で USB Part A に流し、本体のデジタル出力を ffmpeg (avfoundation の 1 番、32 kHz) で録る。
試しの頭 (モードの命令の 0.3 s 前) にパート 16 の短い目印を鳴らし、そこからノートの打点までを測って予定からの遅れを出す
(リセット中に届いたものは受信キューで待つので遅れる)。音色は既定と違うもの (TR-808 / Analog のキット、Square) を指定し、
同じモード・同じ楽器の d = 200 ms の回と最初の 150 ms のスペクトルを比べて、指定が効いたかを見る。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_modewait.py OUT.wav [--reps 3] [--gaps 30,35,40,...] [--modes gs,gm1,gm2,xg]
    local/venv/bin/python tools/hwtest/sc8850_hwtest_modewait.py OUT.wav --judge     (録音済みの OUT.wav と OUT.wav.trials.txt を判定し直す)
"""
import argparse
import os
import statistics
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict

import numpy as np

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
SMFPLAY = os.path.join(ROOT, 'local', 'bin', 'smfplay')
SR = 32000
MODES = {
    'gs': [0xF0, 0x41, 0x10, 0x42, 0x12, 0x40, 0x00, 0x7F, 0x00, 0x41, 0xF7],
    'gm1': [0xF0, 0x7E, 0x7F, 0x09, 0x01, 0xF7],
    'gm2': [0xF0, 0x7E, 0x7F, 0x09, 0x03, 0xF7],
    'xg': [0xF0, 0x43, 0x10, 0x4C, 0x00, 0x00, 0x7E, 0x00, 0xF7],
}
# 音色の指定 (モードの流儀で)。既定 (標準のキット、ピアノ) とはっきり違う音にして、指定が失われたら波形でわかるようにする:
# ドラムは PC 26 (GS: TR-808、GM2 / XG: Analog)、メロディーは PC 81 (Square)
DRUM = {
    'gs': [[0xB9, 0, 0], [0xC9, 25]],
    'gm1': [[0xB9, 0, 0], [0xC9, 25]],
    'gm2': [[0xB9, 0, 120], [0xB9, 32, 0], [0xC9, 25]],
    'xg': [[0xB9, 0, 127], [0xB9, 32, 0], [0xC9, 25]],
}
TONE = {
    'gs': [[0xB0, 0, 0], [0xB0, 32, 0], [0xC0, 80]],
    'gm1': [[0xB0, 0, 0], [0xB0, 32, 0], [0xC0, 80]],
    'gm2': [[0xB0, 0, 121], [0xB0, 32, 0], [0xC0, 80]],
    'xg': [[0xB0, 0, 0], [0xB0, 32, 0], [0xC0, 80]],
}
CLICK = (0.0, [0x9F, 96, 110]), (0.02, [0x8F, 96, 0])   # 試しの頭の目印 (パート 16、モードの命令の 0.3 s 前)
LEAD = 0.3
KINDS = {'drum': (DRUM, [0x99, 36, 100], [0x89, 36, 0], 0.0625), 'tone': (TONE, [0x90, 60, 100], [0x80, 60, 0], 0.3)}


def vlq(n):
    out = [n & 0x7F]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7F))
        n >>= 7
    return bytes(out)


def make_smf(path, trials):
    """trials: [(start s, [(offset s, bytes)])]。1 ティック = 1 ms (分解能 960、テンポ 960000 µs)。"""
    evs = []
    for start, items in trials:
        for off, m in items:
            evs.append((int(round((start + off) * 1000)), len(evs), bytes(m)))
    evs.sort()
    trk, last = bytearray(vlq(0) + b'\xff\x51\x03' + (960000).to_bytes(3, 'big')), 0
    for t, _, m in evs:
        trk += vlq(t - last)
        trk += (b'\xf0' + vlq(len(m) - 1) + m[1:]) if m[0] == 0xF0 else m
        last = t
    trk += vlq(1000) + b'\xff\x2f\x00'
    open(path, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 960) + b'MTrk' + struct.pack('>I', len(trk)) + trk)


def plan(modes, gaps, reps):
    """試しの並び: 名前、始まり (秒)、ノート・オンの時刻 (試しの始まりから)、送るもの。モードは 1 試しごとに替える。"""
    rows, t = [], 0.5
    # 位置合わせ用: 録音の最初の打点がこの試しのノートになるように、余裕のある GS のピアノから始める
    setup, on, off, length = KINDS['tone']
    rows.append(('align tone d=200 rep=0', t, 0.0, [CLICK[0], CLICK[1], (0.3, MODES['gs'])]))
    t += 1.0
    for rep in range(reps):
        for d in gaps:
            for kind, (setup, on, off, length) in KINDS.items():
                for mode in modes:
                    at = LEAD + d / 1000
                    items = list(CLICK) + [(LEAD, MODES[mode])] + [(at, m) for m in setup[mode]] + [(at, on), (at + length, off)]
                    rows.append((f'{mode} {kind} d={d} rep={rep}', t, at, items))
                    t += 1.0
    return rows


def record(out, smf, seconds):
    ff = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'avfoundation', '-i', ':SC-8850 Capture',
                           '-ar', str(SR), '-ac', '2', '-f', 's24le', 'pipe:1'], stdout=subprocess.PIPE)
    chunks = []

    def play():
        time.sleep(0.5)
        subprocess.run([SMFPLAY, 'Part A', smf], capture_output=True)
    th = threading.Thread(target=play, daemon=True)
    th.start()
    total = 0
    while total < (seconds + 3) * SR:
        b = ff.stdout.read(6 * 3200)
        if not b:
            break
        chunks.append(b)
        total += len(b) // 6
    ff.terminate()
    raw = np.frombuffer(b''.join(chunks), np.uint8)
    raw = raw[:len(raw) // 6 * 6].reshape(-1, 3).astype(np.int32)
    v = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
    v = np.where(v >= 1 << 23, v - (1 << 24), v).reshape(-1, 2)
    data = v.astype('<i4')
    b = np.stack([(data >> s) & 0xff for s in (0, 8, 16)], axis=-1).astype(np.uint8).tobytes()
    with open(out, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(b)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 2, SR, SR * 6, 6, 24)
                + b'data' + struct.pack('<I', len(b)) + b)


def read_wav24(path):
    b = open(path, 'rb').read()
    i = b.index(b'data') + 8
    raw = np.frombuffer(b[i:], np.uint8)
    raw = raw[:len(raw) // 6 * 6].reshape(-1, 3).astype(np.int32)
    v = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
    return np.where(v >= 1 << 23, v - (1 << 24), v).reshape(-1, 2)[:, 0].astype(np.float64)


def spec_sim(a, b):
    """2 つの音のスペクトルの似かた: 50 Hz-8 kHz の対数の大きさ (dB、上から 60 dB まで) の相関。位相や打点の細かいずれに左右されない。"""
    f = np.fft.rfftfreq(len(a), 1 / SR)
    band = (f > 50) & (f < 8000)
    def spec(x):
        m = 20 * np.log10(np.abs(np.fft.rfft(x * np.hanning(len(x))))[band] + 1e-9)
        return np.maximum(m, m.max() - 60)
    p, q = spec(a), spec(b)
    p, q = p - p.mean(), q - q.mean()
    return float(np.dot(p, q) / (np.linalg.norm(p) * np.linalg.norm(q) + 1e-9))


def judge(out):
    """試しごとに: 目印の打点からノートの打点までの時間 - 予定 = 遅れ (ms)、d = 200 ms の回の波形との相関 (音色が効いたか)。"""
    rows = [r.split('\t') for r in open(out + '.trials.txt').read().split('\n') if r]
    left = read_wav24(out)
    th = 200 * 256                          # 8850SEQ の判定 (16 ビットで 200) を 24 ビットに
    first = lambda lo, hi: (lo + int(np.argmax(np.abs(left[lo:hi]) > th))) if (np.abs(left[max(0, lo):hi]) > th).any() else None
    click0 = first(0, len(left))
    origin = click0 / SR - float(rows[0][1])        # 録音の時刻 = origin + SMF の時刻
    res = {}
    for name, start, at in rows[1:]:
        c = first(int((origin + float(start) - 0.05) * SR), int((origin + float(start) + 0.1) * SR))
        if c is None:
            res[name] = None
            continue
        origin = c / SR - float(start)              # 目印で合わせ直す (録音と再生の時計のずれ)
        lo = c + int((float(at) - 0.03) * SR)
        n = first(lo, c + int((float(at) + 0.35) * SR))
        if n is None:
            res[name] = (None, None)
            continue
        res[name] = ((n - c) / SR * 1000 - float(at) * 1000, left[n:n + int(0.15 * SR)])
    ref = {}
    for name, r in res.items():
        if r and r[1] is not None and ' d=200 ' in name:
            ref.setdefault(tuple(name.split()[:2]), r[1])
    table = defaultdict(list)
    for name, r in res.items():
        key = name.rsplit(' rep=', 1)[0]
        if r is None:
            table[key].append('目印なし')
        elif r[1] is None:
            table[key].append('鳴らない')
        else:
            w, x = ref[tuple(name.split()[:2])], r[1]
            k = min(len(w), len(x))
            cor = spec_sim(w[:k], x[:k])
            lo, hi = ((30, 55) if 'drum' in name else (100, 150))   # 8850SEQ の「切れる」の窓 (メロディーは 150 ms まで)
            lv = lambda y: float(np.sqrt(np.mean(y[lo * SR // 1000:hi * SR // 1000] ** 2)))
            ratio = lv(x) / max(lv(w), 1e-9)
            table[key].append(f'{r[0]:+5.1f}ms {"同じ音" if cor > 0.9 else "違う音"}({cor:.2f}) {"切れる" if ratio < 0.5 else "音量"}{ratio * 100:.0f}%')
    print('遅れ = ノートが予定より遅れて鳴った時間、同じ音 = d = 200 ms の回とスペクトル (対数の大きさ) の相関 0.9 超 (音色の指定が効いた)、')
    print('音量 = 打点からドラム 30-55 ms / メロディー 100-150 ms の音量の、d = 200 ms の回に対する比 (50 % 未満で「切れる」、8850SEQ の判定と同じ窓)')
    for key in sorted(table, key=lambda k: (k.split()[0], k.split()[1], int(k.split('d=')[1]))):
        print(f'{key:20s} ' + '  '.join(table[key]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--reps', type=int, default=3)
    ap.add_argument('--gaps', default='30,35,38,40,42,45,50,60,80,200')
    ap.add_argument('--modes', default='gs,gm1,gm2,xg')
    ap.add_argument('--judge', action='store_true')
    a = ap.parse_args()
    if not a.judge:
        gaps = [int(x) for x in a.gaps.split(',')]
        assert 200 in gaps, 'd = 200 ms が判定の基準'
        rows = plan(a.modes.split(','), gaps, a.reps)
        smf = os.path.join(tempfile.mkdtemp(), 'modewait.mid')
        end = rows[-1][1] + 1.0                 # 最後に GS リセットで戻す
        make_smf(smf, [(start, items) for _, start, _, items in rows] + [(end, [(0.0, MODES['gs'])])])
        with open(a.out + '.trials.txt', 'w') as f:
            f.write('\n'.join(f'{n}\t{start}\t{at}' for n, start, at, _ in rows) + '\n')
        print(f'{len(rows)} 回の試し、約 {rows[-1][1] + 1:.0f} 秒')
        record(a.out, smf, rows[-1][1] + 1.5)
    judge(a.out)


if __name__ == '__main__':
    main()
