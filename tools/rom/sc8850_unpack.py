#!/usr/bin/env python3
"""SC-8850 の波形 ROM を鳴らせるファイルにほどく。データ ROM のサンプルの表のサンプルをすべて
FCE-DPCM で解き (tools/rom/sc8850_wave.py)、smpl チャンク (基準の鍵、ループ) つきの 24 ビットのモノラルの WAV にする。
ほかに index.json (サンプル -> 番地、基準の鍵、ループ、それを使うマルチサンプル) と
multisamples.json (鍵の範囲) を書く。

    local/venv/bin/python tools/rom/sc8850_unpack.py DATA.bin local/rom/unpacked [--rate 32000]

18 ビットの累算器 (accumulator) は 24 ビットに左詰めで書く (x << 6) ので、レベルは失わない。
サンプルは 32 kHz で蓄えてある。サンプルの記録はどれも、ファームが再生のときに足す細かい音高 (+4-5、0.1 セント単位、1024 = 0) を持つ。
これはループの長さの丸めを直すもので (足すと 1 周期のループは基準の 1 セント以内に収まる)、32 kHz の生のデータは
その分ずれている (Piano 1: データは 4-25 セント高い)。smpl チャンクには基準 + 細かい音高 (unity note と端数) を入れる。
ループ自身の細かい音高 (+14-15、ボイスがループに入ると足す) は入れる場所がないので、
index.json にだけ書く。
"""
import argparse
import json
import os
import re
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
from sc8850_rom import Rom  # noqa: E402
import sc8850_wave  # noqa: E402


def wav24(path, x, rate, root, loop, fine=0.0):
    """x: int の配列 (18 ビット符号付き)。loop: (start, end) のフレームの番号 (両端を含む)、または None。"""
    v = (x.astype(np.int32) << 6)
    b = v.astype('<i4').view(np.uint8).reshape(-1, 4)[:, :3].tobytes()
    smpl = b''
    if loop is not None:
        period = round(1e9 / rate)
        # データは基準から -fine セントずれて鳴る: unity note + 半音の上向きの端数
        p = root - fine / 100
        unity = int(np.floor(p))
        frac = min(int(round((p - unity) * 2 ** 32)), 2 ** 32 - 1)
        smpl = struct.pack('<4sI9I6I', b'smpl', 36 + 24, 0, 0, period, unity, frac, 0, 0, 1, 0,
                           0, 0, loop[0], loop[1], 0, 0)
    fmt = struct.pack('<4sIHHIIHH', b'fmt ', 16, 1, 1, rate, rate * 3, 3, 24)
    data = struct.pack('<4sI', b'data', len(b)) + b + (b'\0' if len(b) & 1 else b'')
    body = b'WAVE' + fmt + data + smpl
    with open(path, 'wb') as f:
        f.write(struct.pack('<4sI', b'RIFF', len(body)) + body)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('data_rom')
    ap.add_argument('out')
    ap.add_argument('--rate', type=int, default=32000)
    a = ap.parse_args()
    rom = Rom(a.data_rom)
    os.makedirs(os.path.join(a.out, 'samples'), exist_ok=True)

    users = {}
    mss = []
    for m in range(rom.ms_count):
        ms = rom.multisample(m)
        mss.append(ms)
        for z in ms['zones']:
            users.setdefault(z['sample'], []).append({'multisample': m, 'name': ms['name'], 'lo': z['lo'], 'hi': z['hi']})

    index, frames = [], 0
    for n in range(rom.sample_count):
        s = rom.sample(n)
        b0 = rom.d[rom.samples_at + n * 22]
        start, end, lp = s['start'] & 0xFFFFFF, s['end'] & 0xFFFFFF, s['loop'] & 0xFFFFFF
        e = {'sample': n, 'bank': b0, 'start': start, 'loop': lp, 'end': end, 'root': s['root'],
             'raw': rom.d[rom.samples_at + n * 22:rom.samples_at + (n + 1) * 22].hex(),
             'usedBy': users.get(n, [])}
        # MT_VIO2 の 2 つのサンプルは、始まりより少し前へループで戻る: 前の番地から解き、
        # 音の始まりは startFrame で示す
        first = min(start, lp)
        if not (first <= start <= end and lp <= end) or end - first > 0x100000:
            e['skipped'] = 'address range out of order'
            index.append(e)
            continue
        x = sc8850_wave.decode(b0, first, end)
        u = users.get(n)
        tag = re.sub(r'[^A-Za-z0-9.+-]+', '_', u[0]['name']).strip('_') + f"_{u[0]['lo']}-{u[0]['hi']}" if u else 'unused'
        fn = f'{n:04d}_{tag}.wav'
        rec = rom.d[rom.samples_at + n * 22:rom.samples_at + (n + 1) * 22]
        fine = (int.from_bytes(rec[4:6], 'big') - 1024) / 10
        e.update(fineCents=fine, loopFineCents=(int.from_bytes(rec[14:16], 'big') - 1024) / 10)
        wav24(os.path.join(a.out, 'samples', fn), x, a.rate, s['root'], (lp - first, end - first), fine)
        e.update(file=fn, frames=len(x), startFrame=start - first, loopFrame=lp - first, peakDb=round(20 * np.log10(max(1, np.abs(x).max()) / 131072), 2))
        index.append(e)
        frames += len(x)

    json.dump({'rate': a.rate, 'sampleCount': rom.sample_count, 'frames': frames, 'samples': index},
              open(os.path.join(a.out, 'index.json'), 'w'), indent=1)
    json.dump(mss, open(os.path.join(a.out, 'multisamples.json'), 'w'), indent=1)
    written = sum(1 for e in index if 'file' in e)
    print(f'サンプル {written}/{rom.sample_count}、{frames} フレーム ({a.rate} Hz で {frames / a.rate / 60:.1f} 分)、'
          f'マルチサンプル {len(mss)}、使われないサンプル {sum(1 for e in index if not e["usedBy"])}')


if __name__ == '__main__':
    main()
