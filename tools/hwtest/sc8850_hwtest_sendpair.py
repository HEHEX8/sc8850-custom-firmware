#!/usr/bin/env python3
"""実機: 不具合候補 #41 (ポート C / D の旋律パートとドラムで、コーラスとディレイの送りが片方しか効かない)。

ポートごとに SMF を作って local/bin/smfplay で流し、本体のデジタル出力を ffmpeg (avfoundation の 1 番、32 kHz) で録る。
1 回の試しは「送り (CC91 = 0、CC93、CC94) → 2 s → ノート 0.3 s → 余韻」。条件ごとに コーラス 0 → 127 → 0 の 3 回を鳴らし、
「コーラス 127 と 0 の差」を「同じ設定 2 回の差 (雑音の床)」と比べる。コーラスが効いていれば差は床より大きい。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_sendpair.py OUTDIR
    local/venv/bin/python tools/hwtest/sc8850_hwtest_sendpair.py OUTDIR --judge   (録音済みを判定し直す)
    local/venv/bin/python tools/hwtest/sc8850_hwtest_sendpair.py OUTDIR --lend    (Build 0068 の貸し出し: 鳴っている A1 のセルを
        C1 が借りても A1 の音が変わらないか。A1 の Organ を 4 s 鳴らし、1.5 s で C1 がコーラス 127 + ディレイ 64 にする回と、
        何もしない回を 2 回ずつ録って比べる。C2 が先にセル 0x10 を借りるので、C1 は A1 のセル 0x11 を借りる)
"""
import argparse
import os
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sc8850_hwtest_modewait import make_smf, read_wav24, SMFPLAY, SR  # noqa: E402

GS_RESET = [0xF0, 0x41, 0x10, 0x42, 0x12, 0x40, 0x00, 0x7F, 0x00, 0x41, 0xF7]


def gs(addr, data):
    s = sum(addr + data)
    return [0xF0, 0x41, 0x10, 0x42, 0x12] + addr + data + [(128 - s % 128) % 128, 0xF7]


TRIAL = 4.5
SETTLE = 2.0   # 送りを変えてからノートまで (ポート A / B のコーラス量は DSP の係数がゆっくり動くので待つ)
# (名前, smfplay の行き先, チャンネル, 鍵, ドラムの楽器の NRPN)
SETS = [('portA_part1', 'Part A', 0, 60, []), ('portC_part1', 'Part C', 0, 60, []),
        ('portA_drum38', 'Part A', 9, 38, [(0x1E, 127), (0x1F, 127)])]
CASES = [(dly, cho, rep) for dly in (0, 64) for cho, rep in ((0, 0), (127, 0), (0, 1))]


def plan(ch, key, nrpn):
    items = [(0.0, GS_RESET), (0.2, gs([0x40, 0x01, 0x3A], [0x7F])), (0.25, gs([0x40, 0x01, 0x58], [0x7F])),
             (0.3, [0xB0 | ch, 7, 100])]
    for i, (msb, v) in enumerate(nrpn):
        t = 0.35 + 0.05 * i
        items += [(t, [0xB0 | ch, 99, msb]), (t + 0.01, [0xB0 | ch, 98, key]), (t + 0.02, [0xB0 | ch, 6, v])]
    trials, t0 = [(0.0, items)], 1.0
    rows = []
    for dly, cho, rep in CASES:
        ev = [(0.0, [0xB0 | ch, 91, 0]), (0.01, [0xB0 | ch, 93, cho]), (0.02, [0xB0 | ch, 94, dly]),
              (SETTLE, [0x90 | ch, key, 100]), (SETTLE + 0.3, [0x80 | ch, key, 0])]
        trials.append((t0, ev))
        rows.append((f'dly{dly} cho{cho} rep{rep}', t0 + SETTLE))
        t0 += TRIAL
    return trials, rows, t0


def record(out, smf, dest, seconds):
    ff = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'avfoundation', '-i', ':SC-8850 Capture',
                           '-ar', str(SR), '-ac', '2', '-f', 's24le', 'pipe:1'], stdout=subprocess.PIPE)
    chunks = []
    th = threading.Thread(target=lambda: (time.sleep(0.5), subprocess.run([SMFPLAY, dest, smf], capture_output=True)), daemon=True)
    th.start()
    total = 0
    while total < (seconds + 2) * SR:
        b = ff.stdout.read(6 * 3200)
        if not b:
            break
        chunks.append(b)
        total += len(b) // 6
    ff.terminate()
    raw = b''.join(chunks)
    raw = raw[:len(raw) // 6 * 6]
    import struct
    with open(out, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(raw)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 2, SR, SR * 6, 6, 24)
                + b'data' + struct.pack('<I', len(raw)) + raw)


def read_stereo(path):
    b = open(path, 'rb').read()
    i = b.index(b'data') + 8
    raw = np.frombuffer(b[i:], np.uint8)
    raw = raw[:len(raw) // 6 * 6].reshape(-1, 3).astype(np.int32)
    v = raw[:, 0] | (raw[:, 1] << 8) | (raw[:, 2] << 16)
    return np.where(v >= 1 << 23, v - (1 << 24), v).reshape(-1, 2).astype(np.float64)


def db(x):
    return 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9) - 20 * np.log10(2 ** 23)


def judge(outdir):
    for name, _, _, _, _ in SETS:
        path = os.path.join(outdir, f'{name}.wav')
        a = read_stereo(path)
        rows = [r.split('\t') for r in open(path + '.trials.txt').read().split('\n') if r]
        mono = np.abs(a).sum(axis=1)
        th = 4096
        # 最初の試しの打点で録音と SMF の時刻を合わせ、以後は試しごとに打点を探す
        first = int(np.argmax(mono > th))
        origin = first / SR - float(rows[0][1])
        takes = {}
        for label, at in rows:
            lo = int((origin + float(at) - 0.1) * SR)
            seg = mono[lo:lo + int(0.4 * SR)]
            if not (seg > th).any():
                takes[label] = None
                continue
            o = lo + int(np.argmax(seg > th))
            origin = o / SR - float(at)
            takes[label] = a[o - 64:o - 64 + int(2.2 * SR)]
        print(f'== {name}')
        for dly in (0, 64):
            r0, r1, c = (takes.get(f'dly{dly} cho0 rep0'), takes.get(f'dly{dly} cho0 rep1'), takes.get(f'dly{dly} cho127 rep0'))
            if r0 is None or r1 is None or c is None:
                print(f'   ディレイ {dly:2d}: 鳴らない回あり')
                continue
            # 頭 0.2 s (直接音) の相互相関で、基準 (1 回目のコーラス 0) にサンプル単位で合わせる
            def align(x):
                best = max(range(-48, 49), key=lambda s: float(np.dot(np.roll(x, s, 0)[:6400, 0], r0[:6400, 0])))
                return np.roll(x, best, 0), best
            c2, sc = align(c)
            r2, sr_ = align(r1)
            sl = slice(200, len(r0) - 200)
            print(f'   ディレイ {dly:2d}: 出力 {db(r0[sl]):6.1f} dBFS / コーラス 127 − 0 の差 {db(c2[sl] - r0[sl]):6.1f} dBFS '
                  f'(ずらし {sc:+d}) / 同じ設定 2 回の差 {db(r2[sl] - r0[sl]):6.1f} dBFS (ずらし {sr_:+d})')


def lend_plan(change):
    """Part A に流す SMF と、Part C に流す SMF (同じ時刻の並び)。"""
    a = [(0.0, GS_RESET), (0.2, gs([0x40, 0x01, 0x3A], [0x7F])), (0.25, gs([0x40, 0x01, 0x58], [0x7F])),
         (0.3, [0xC0, 16]), (0.35, [0xB0, 91, 0]), (0.36, [0xB0, 93, 0]), (0.37, [0xB0, 94, 0]),
         (2.0, [0x90, 60, 100]), (6.0, [0x80, 60, 0])]
    c = [(1.0, [0xB1, 93, 64]), (1.01, [0xB1, 94, 64]), (1.02, [0xB0, 91, 0])]
    if change:
        c += [(3.5, [0xB0, 93, 127]), (3.51, [0xB0, 94, 64])]
    return [(0.0, a)], [(0.0, c)]


def lend(outdir):
    takes = {}
    for change in (False, True, False, True):
        a, c = lend_plan(change)
        fa, fc = (os.path.join(tempfile.mkdtemp(), n) for n in ('a.mid', 'c.mid'))
        make_smf(fa, a)
        make_smf(fc, c)
        n = sum(1 for k in takes if k[0] == change)
        out = os.path.join(outdir, f'lend_{"change" if change else "none"}{n}.wav')
        ff = subprocess.Popen(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'avfoundation', '-i', ':SC-8850 Capture',
                               '-ar', str(SR), '-ac', '2', '-f', 's24le', 'pipe:1'], stdout=subprocess.PIPE)
        def play():
            time.sleep(0.5)
            pc = subprocess.Popen([SMFPLAY, 'Part C', fc], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            subprocess.run([SMFPLAY, 'Part A', fa], capture_output=True)
            pc.wait()
        threading.Thread(target=play, daemon=True).start()
        chunks, total = [], 0
        while total < 9 * SR:
            b = ff.stdout.read(6 * 3200)
            if not b:
                break
            chunks.append(b)
            total += len(b) // 6
        ff.terminate()
        raw = b''.join(chunks)
        raw = raw[:len(raw) // 6 * 6]
        import struct
        with open(out, 'wb') as f:
            f.write(b'RIFF' + struct.pack('<I', 36 + len(raw)) + b'WAVEfmt ' + struct.pack('<IHHIIHH', 16, 1, 2, SR, SR * 6, 6, 24)
                    + b'data' + struct.pack('<I', len(raw)) + raw)
        x = read_stereo(out)
        o = int(np.argmax(np.abs(x).sum(axis=1) > 4096))
        takes[(change, n)] = x[o:o + int(4.0 * SR)]
    r = takes[(False, 0)]
    def align(x):
        best = max(range(-48, 49), key=lambda s: float(np.dot(np.roll(x, s, 0)[:6400, 0], r[:6400, 0])))
        return np.roll(x, best, 0)
    sl = slice(int(1.6 * SR), int(3.9 * SR))      # C1 が借りた後 (打点から 1.5 s 以降) の A1 の音
    print(f'A1 の出力 {db(r[sl]):6.1f} dBFS')
    for key, nm in [((False, 1), '何もしない 2 回目'), ((True, 0), 'C1 が借りる 1 回目'), ((True, 1), 'C1 が借りる 2 回目')]:
        print(f'   {nm}: 1 回目 (何もしない) との差 {db(align(takes[key])[sl] - r[sl]):6.1f} dBFS')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('outdir')
    ap.add_argument('--judge', action='store_true')
    ap.add_argument('--lend', action='store_true')
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)
    if a.lend:
        lend(a.outdir)
        return
    if not a.judge:
        for name, dest, ch, key, nrpn in SETS:
            trials, rows, total = plan(ch, key, nrpn)
            smf = os.path.join(tempfile.mkdtemp(), f'{name}.mid')
            make_smf(smf, trials)
            out = os.path.join(a.outdir, f'{name}.wav')
            record(out, smf, dest, total)
            open(out + '.trials.txt', 'w').write('\n'.join(f'{l}\t{t}' for l, t in rows) + '\n')
    judge(a.outdir)


if __name__ == '__main__':
    main()
