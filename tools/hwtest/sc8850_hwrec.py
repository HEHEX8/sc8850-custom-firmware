#!/usr/bin/env python3
"""実機で SMF を鳴らしながら、デジタル出力 ("SC-8850 Capture"、32 kHz、CoreAudio から local/bin/audiorec で) を録る (第 117 回、2026-12-15)。

    local/venv/bin/python tools/hwtest/sc8850_hwrec.py SONG.mid OUT.wav|OUT.npy 秒 [--port "SC-8850 Part"] [--pre 0.7]

- .wav なら 24 ビットの WAV、.npy なら -1〜1 の float32 (ステレオ) で書く
- 録音を始めて --pre 秒後に local/bin/smfplay で送る (SMF の FF 21 のポートは Part A〜D に振り分けられる)
- 終わりに、最初に 0 でない標本と、0.05 を超える最初の標本の時刻を出す (録音の頭には前の回の残りが入ることがある)
"""
import argparse
import os
import struct
import subprocess
import tempfile
import time

import numpy as np

SR = 32000
ROOT = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
SMFPLAY = os.path.join(ROOT, 'local', 'bin', 'smfplay')
AUDIOREC = os.path.join(ROOT, 'local', 'bin', 'audiorec')


def record(smf, dur, port='SC-8850 Part', pre=0.7):
    """録音を -2^23〜2^23 の int32 (標本, 2) で返す。
    CoreAudio から直接録る local/bin/audiorec を使う (ffmpeg の avfoundation は、壊れた包み "Invalid PCM packet" のあとで
    標本の枠がずれ、24 ビットでも 32 ビットでも途中から大きな雑音になった: 第 117 回)。"""
    tmp = tempfile.mkdtemp()
    wav = os.path.join(tmp, 'rec.wav')
    rec = subprocess.Popen([AUDIOREC, 'SC-8850', str(dur), wav], stdout=subprocess.PIPE, text=True)
    line = rec.stdout.readline()
    if 'start' not in line:
        raise RuntimeError('audiorec が始まらない: ' + line)
    time.sleep(pre)
    subprocess.run([SMFPLAY, port, smf], capture_output=True)
    rec.wait()
    raw = open(wav, 'rb').read()
    k = raw.index(b'data') + 8
    x = np.frombuffer(raw[k:], '<f4').reshape(-1, 2)
    os.remove(wav); os.rmdir(tmp)
    return np.round(x.astype(np.float64) * (1 << 23)).astype(np.int32)


def write_wav24(path, v):
    data = v.astype('<i4')[:, :, None].view(np.uint8)[:, :, :3].tobytes()
    with open(path, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVE' + b'fmt ' +
                struct.pack('<IHHIIHH', 16, 1, 2, SR, SR * 6, 6, 24) + b'data' + struct.pack('<I', len(data)) + data)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('smf')
    ap.add_argument('out')
    ap.add_argument('seconds', type=float)
    ap.add_argument('--port', default='SC-8850 Part')
    ap.add_argument('--pre', type=float, default=0.7)
    a = ap.parse_args()
    v = record(a.smf, a.seconds, a.port, a.pre)
    if a.out.endswith('.npy'):
        np.save(a.out, (v / float(1 << 23)).astype(np.float32))
    else:
        write_wav24(a.out, v)
    m = np.abs(v).max(1)
    nz, big = np.nonzero(m > 0)[0], np.nonzero(m > 0.05 * (1 << 23))[0]
    print(f'{a.out}: {len(v) / SR:.1f} s, peak {m.max() / (1 << 23):.4f}, 最初に 0 でない '
          f'{nz[0] / SR if len(nz) else None}, 0.05 を超える最初 {big[0] / SR if len(big) else None}')
