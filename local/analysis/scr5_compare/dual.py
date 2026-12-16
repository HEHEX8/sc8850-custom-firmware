#!/usr/bin/env python3
"""SC-8850 と 03-SC-R5 (DAM-G70 の音源ボード) に同じ SMF の区間を同時に流して録る (音色の聞き比べ)。
録音はどちらも RP2040 の I2S 取り込み (SC-8850 Capture / 03-SC-R5 Capture、32 kHz)。
SC-8850 は USB の Part A / B へ、03-SC-R5 は取り込み基板の DIN MIDI Out 1 / 2 へ。SMF のポート (FF 21) を保つ。

    local/venv/bin/python local/analysis/scr5_compare/dual.py 名前 曲.mid 開始秒 長さ [パート ...]

パートは A1〜A16 / B1〜B16 (指定するとそのパートのノートだけ鳴らす。設定は全パート分送る)。
出力: local/analysis/scr5_compare/rec/名前_sc.wav / _r5.wav / _pro.wav (つながっている機器の分)
"""
import os
import struct
import subprocess
import sys
import time

R = os.path.abspath(__file__).split('/local/')[0]
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, f'{R}/local/analysis/xg_hw')
sys.path.insert(0, f'{R}/local/analysis/xg_calib')
import part_levels as P  # noqa: E402

ALL = {'sc': ('SC-8850 Part', 'SC-8850 Capture'),
       'r5': ('03-SC-R5 Capture MIDI Out', '03-SC-R5 Capture'),
       'pro': ('SC-88Pro Capture MIDI Out', 'SC-88Pro Capture')}


def present():
    """つながっている機器だけ (MIDI の口があるもの)"""
    names = subprocess.run([f'{R}/local/bin/smfplay'], capture_output=True, text=True)
    names = names.stdout + names.stderr
    return {k: v for k, v in ALL.items() if v[0] in names}


DEV = present()
# 頭で両機をそろえる: システム・モード (03-SC-R5 は 40 4x 19 を GS リセットで戻さないため) と GS リセット
RESET = ['f0 41 10 42 12 00 00 7f 00 01 f7', 'wait:200', 'f0 41 10 42 12 40 00 7f 00 41 f7', 'wait:200']
SILENCE = ' '.join(f'{0xb0 | c:02x} 78 00 {0xb0 | c:02x} 7b 00' for c in range(16))


def events_with_port(path):
    """(秒, バイト列, ポート) の列"""
    tv = P.timed(path)
    evs, _, _ = P.X.events(path)
    return [(t, bytes(b), p) for (t, b), (_, _, p) in zip(tv, evs)]


def write_smf(evs, path):
    """(秒, バイト列, ポート) をポートごとのトラック (FF 21) にして書く。1 tick = 1 ms"""
    tracks = []
    for port in sorted({p for _, _, p in evs}):
        body, last = bytearray(b'\x00\xff\x21\x01' + bytes([port])), 0
        if port == 0:
            body += b'\x00\xff\x51\x03\x07\xa1\x20'                 # 500000 us / 四分音符
        for t, b, p in sorted((e for e in evs if e[2] == port), key=lambda e: e[0]):
            tick = int(round(t * 1000))
            d, v = tick - last, bytearray()
            last = tick
            v.append(d & 0x7f)
            d >>= 7
            while d:
                v.insert(0, 0x80 | (d & 0x7f))
                d >>= 7
            body += v
            if b[0] == 0xf0:
                n = len(b) - 1
                body += b'\xf0' + bytes([n]) + b[1:]                 # SysEx は 127 バイト未満
            else:
                body += b
        body += b'\x00\xff\x2f\x00'
        tracks.append(b'MTrk' + struct.pack('>I', len(body)) + body)
    open(path, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 1, len(tracks), 500) + b''.join(tracks))


def cut(path, start, secs, parts):
    """開始より前の設定は頭に 20 ms 間隔でまとめ、区間のノートを 0.5 秒後から。parts があればそのノートだけ"""
    keep = None
    if parts:
        keep = {('AB'.index(s[0]), int(s[1:]) - 1) for s in parts}
    evs = events_with_port(path)
    # 区間より前の設定: SysEx と RPN / NRPN まわりの CC はそのまま、ほかの CC・音色・ベンドなどは最後の値だけ (元の順に)
    last = {}
    for k, (t, b, p) in enumerate(evs):
        if t >= start or b[0] & 0xf0 in (0x80, 0x90):
            continue
        s = b[0] & 0xf0
        if b[0] == 0xf0 or (s == 0xb0 and b[1] in (6, 38, 98, 99, 100, 101)):
            key = k
        else:
            key = (p, b[0], b[1] if s in (0xa0, 0xb0) else None)
        last[key] = (k, b, p)
    pre = [(b, p) for k, b, p in sorted(last.values(), key=lambda e: e[0])]
    out = [(0.01 * k, b, p) for k, (b, p) in enumerate(pre)]
    t0 = 0.01 * len(pre) + 0.5
    for t, b, p in evs:
        if not start <= t < start + secs:
            continue
        if keep is not None and b[0] & 0xf0 in (0x80, 0x90) and (p, b[0] & 15) not in keep:
            continue
        out.append((t0 + t - start, b, p))
    # 終わりに全ポートの音を止める
    for p in (0, 1):
        for c in range(16):
            out.append((t0 + secs, bytes([0xb0 | c, 0x7b, 0]), p))
    return out, t0 + secs


def sysex(port, *msgs):
    for m in msgs:
        subprocess.run([f'{R}/local/bin/sysexio', port, m] if not m.startswith('wait') else ['sleep', str(int(m[5:]) / 1000)],
                       capture_output=True)


if __name__ == '__main__':
    name, song, start, secs = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
    parts = sys.argv[5:]
    os.makedirs(f'{HERE}/rec', exist_ok=True)
    evs, total = cut(song, start, secs, parts)
    smf = f'{HERE}/rec/{name}.mid'
    write_smf(evs, smf)
    for dev in DEV:                    # 両機をそろえる (ポート A へ)
        port = DEV[dev][0] + (' A' if dev == 'sc' else ' 1')
        subprocess.run([f'{R}/local/bin/sysexio', port] + RESET + [SILENCE, 'wait:100'], capture_output=True)
    recs = []
    for dev, (_, inp) in DEV.items():
        out = f'{HERE}/rec/{name}_{dev}.wav'
        p = subprocess.Popen([f'{R}/local/bin/audiorec', inp, str(total + 2.5), out], stdout=subprocess.PIPE, text=True)
        p.stdout.readline()
        recs.append((p, out))
    time.sleep(0.3)
    plays = [subprocess.Popen([f'{R}/local/bin/smfplay', port, smf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
             for port, _ in DEV.values()]
    for p, out in recs:
        p.communicate()
        print(out, flush=True)
    for p in plays:
        if p.poll() is None:
            p.terminate()
