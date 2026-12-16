#!/usr/bin/env python3
"""SC-8850 のエミュ (local xptrace) を K 台並べて SMF を鳴らし、出力を足して 32 kHz ステレオの WAV に書く (録音用、実機超え)。
実機を K 台つないで鳴らすのと同じ考えで、ボイスの上限が 128 × K になる。ファームはさわらない。

    local/venv/bin/python tools/common/smf_multi_xptrace.py SONG.mid OUT.wav [--units 2] [--tail 3] [--pin 10,3] [--stems]

振り分け (第 117 回、2026-12-15):
- ノート・オン: そのポート・チャンネル・鍵がどこかで押さえられていればその台 (1 台で鳴らすのと同じ鳴り直しにする)。
  そうでなければ「押さえている音の数 + 直近 --decay 秒に離した音の重み」が一番少ない台へ。
- ノート・オフ: そのノート・オンを受けた台へ。
- それ以外 (CC・ピッチベンド・プログラム・チェンジ・アフタータッチ・SysEx): 全台へ。
- インサーション・エフェクト (EFX) は足し算どおりに振る舞わない (歪みなど) ので、EFX をかけたパート
  (GS の 40 4x 22 に 0 以外が来たパート、ここでは受信チャンネルは既定のままとみなす) と --pin のチャンネルは台 0 だけで鳴らす。
環境変数 (XPTRACE_CPUSCALE / XPTRACE_GHOSTDAMP など) はどの台にも効く。
"""
import argparse
import os
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from smf_to_xptrace import events  # noqa: E402

# GS のパート番号の下位ニブル (40 1x / 40 4x の x) → MIDI チャンネル (0 始まり)。x=0 がパート 10
PART_NIBBLE_TO_CH = {0: 9, **{i: i - 1 for i in range(1, 10)}, **{i: i for i in range(10, 16)}}


def efx_pin(m):
    """GS の EFX のかけ先 (40 4x 22) の DT1 なら (チャンネル, 0 以外か) を返す。ブロックの書き込みにも対応する。"""
    if len(m) < 10 or m[0] != 0xf0 or m[1] != 0x41 or m[3] != 0x42 or m[4] != 0x12:
        return None
    a = (m[5] << 16) | (m[6] << 8) | m[7]
    data = m[8:-2] if m[-1] == 0xf7 else m[8:-1]
    for i, v in enumerate(data):
        ai = a + i
        if (ai >> 16) == 0x40 and ((ai >> 8) & 0xf0) == 0x40 and (ai & 0xff) == 0x22:
            return PART_NIBBLE_TO_CH[(ai >> 8) & 0x0f], v != 0
    return None


def route(path, units, tail, pin, decay):
    """全台に同じ待ちを並べ、MIDI の行は振り分けた台にだけ書いた台本を K 本作る。"""
    evs, tempos, div = events(path)
    scripts = [X.Script() for _ in range(units)]
    for s in scripts:
        s.lines.append('writes 0')
        s.wait(0.1)
    ported = any(port for _, _, port in evs)
    held = {}                      # (ポート, チャンネル, 鍵) → 押さえている台の並び (先に押した順)
    load = [0] * units             # 押さえている音の数
    released = [[] for _ in range(units)]   # 離した時刻の並び (残響・リリースの分の重み)
    pinned = set((0, c) for c in pin)
    stat = {'notes': [0] * units, 'pinned': 0, 'efx_parts': set()}
    sec, last_tick, ti, tempo, last_sec = 0.0, 0, 0, tempos[0][1], 0.0

    def emit(u, m, port):
        if ported:
            scripts[u].lines.append(f'midip {port} ' + ' '.join(f'{x:02x}' for x in m))
        else:
            scripts[u].midi(m)

    for t, m, port in evs:
        while ti < len(tempos) and tempos[ti][0] <= t:
            sec += (tempos[ti][0] - last_tick) * tempo / div / 1e6
            last_tick, tempo = tempos[ti][0], tempos[ti][1]
            ti += 1
        sec += (t - last_tick) * tempo / div / 1e6
        last_tick = t
        if sec > last_sec:
            for s in scripts:
                s.wait(sec - last_sec)
            last_sec = sec
        st = m[0]
        kind = st & 0xf0
        if kind in (0x80, 0x90) and len(m) >= 3:
            ch, key = st & 0x0f, m[1]
            k = (port, ch, key)
            if kind == 0x90 and m[2] > 0:
                if (port, ch) in pinned:
                    u = 0
                    stat['pinned'] += 1
                elif held.get(k):
                    u = held[k][0]
                else:
                    for r in released:
                        while r and r[0] < sec - decay:
                            r.pop(0)
                    u = min(range(units), key=lambda i: (load[i] + 0.5 * len(released[i]), i))
                held.setdefault(k, []).append(u)
                load[u] += 1
                stat['notes'][u] += 1
                emit(u, m, port)
            else:
                lst = held.get(k)
                if lst:
                    u = lst.pop(0)
                    load[u] -= 1
                    released[u].append(sec)
                    emit(u, m, port)
                else:
                    for u in range(units):     # 押した記録のないノート・オフは全台へ (害はない)
                        emit(u, m, port)
            continue
        p = efx_pin(m)
        if p is not None:
            ch, on = p
            if on:
                pinned.add((port, ch))
                stat['efx_parts'].add((port, ch))
            else:
                pinned.discard((port, ch))
        for u in range(units):
            emit(u, m, port)
    for s in scripts:
        s.wait(tail)
    return scripts, stat


def run_one(lines, tag):
    tmp = tempfile.mkdtemp()
    raw = os.path.join(tmp, 'a.raw')
    env = dict(os.environ)
    if env.get('XPTRACE_GHOSTDEBUG'):
        env['XPTRACE_GHOSTDEBUG'] = f'{env["XPTRACE_GHOSTDEBUG"]}.{tag}'   # 台ごとに分ける
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), raw], input='\n'.join(lines) + '\n',
                   text=True, check=True, capture_output=True, env=env)
    return np.fromfile(raw, np.float32).reshape(-1, 2)


def write_wav(out, a):
    v = (np.clip(a, -1, 1) * 32767).astype('<i2')
    data = v.tobytes()
    with open(out, 'wb') as f:
        f.write(b'RIFF' + struct.pack('<I', 36 + len(data)) + b'WAVE' +
                struct.pack('<4sIHHIIHH', b'fmt ', 16, 1, 2, 32000, 128000, 4, 16) + b'data' + struct.pack('<I', len(data)) + data)


def render(path, out, units=2, tail=3.0, pin=(), decay=1.0, patch=None, stems=False):
    scripts, stat = route(path, units, tail, pin, decay)
    if patch:
        pre = [l for l in open(patch).read().splitlines() if l.strip()]
        for s in scripts:
            s.lines = pre + s.lines
    with ThreadPoolExecutor(units) as ex:
        outs = list(ex.map(lambda i: run_one(scripts[i].lines, i), range(units)))
    n = min(len(a) for a in outs)
    mix = sum(a[:n] for a in outs)
    write_wav(out, mix)
    if stems:
        base, ext = os.path.splitext(out)
        for i, a in enumerate(outs):
            write_wav(f'{base}.unit{i}{ext}', a[:n])
    return n / 32000, float(np.abs(mix).max()), stat


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('smf')
    ap.add_argument('out')
    ap.add_argument('--units', type=int, default=2)
    ap.add_argument('--tail', type=float, default=3.0)
    ap.add_argument('--pin', default='', help='台 0 だけで鳴らす MIDI チャンネル (1 始まり、カンマ区切り)')
    ap.add_argument('--decay', type=float, default=1.0, help='離した音を負荷に数える秒数')
    ap.add_argument('--patch')
    ap.add_argument('--stems', action='store_true', help='台ごとの WAV も書く')
    a = ap.parse_args()
    pin = [int(c) - 1 for c in a.pin.split(',') if c.strip()]
    dur, peak, stat = render(a.smf, a.out, a.units, a.tail, pin, a.decay, a.patch, a.stems)
    print(f'{a.out}: {a.units} 台, {dur:.1f} s, peak {20 * np.log10(max(peak, 1e-9)):.1f} dBFS, '
          f'ノート・オン 台ごと {stat["notes"]}, 台 0 に固定 {stat["pinned"]}, EFX のパート {sorted(stat["efx_parts"])}')
