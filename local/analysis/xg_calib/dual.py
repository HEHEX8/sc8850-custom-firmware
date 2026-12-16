#!/usr/bin/env python3
"""MU1000 と SC-8850 に同じ刺激を同時に流して録る (第 111 回、XG のエフェクトの校正)。

MU1000: SD-90 の MIDI OUT 1 (CoreMIDI「EDIROL SD-90 ポート3」) → MU1000、MU1000 の S/PDIF → SD-90 → 録音「EDIROL SD-90」(44.1 kHz)。
SC-8850: USB の Part A (smfplay「SC-8850 Part」)、録音「SC-8850 Capture」(32 kHz)。
刺激は [(秒, メッセージ)] の並び。SMF (1 tick = 1 ms) に書いて、2 つの smfplay で同時に流す。録音は 32 kHz の float にそろえて返す。
最初に MARK (ドラムの Side Stick、ほかの効果の送り 0 のパート 16) を鳴らし、各録音の中でその立ち上がりを 0 秒とする。
"""
import os
import struct
import subprocess
import tempfile
import time
import numpy as np

R = os.path.abspath(__file__).split('/local/')[0]
OUT = f'{R}/local/hwtest/xg_calib'
MU_PORT, SC_PORT = 'EDIROL SD-90 ポート3', 'SC-8850 Part'
SD90_PORT = 'EDIROL SD-90 ポート1'          # SD-90 自身 (ミキサーの設定を送る)
MU_IN, SC_IN = 'EDIROL SD-90', 'SC-8850 Capture'
# 録音は local/bin/audiorec (CoreAudio の AudioQueue、tools/hwtest/audiorec.swift)。ffmpeg の avfoundation は SD-90 でサンプルの
# かたまりを落とし、時間が約 15 % 詰まっていた (2026-10-22: 0.5 秒おきのクリックが 407〜453 ms、要求 6 秒で 5.0 秒)
XG_ON = bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7')
MARK_SETUP = [bytes.fromhex('bf 00 7f'), bytes.fromhex('bf 20 00'), bytes.fromhex('cf 00'),   # パート 16 をドラムに
              bytes.fromhex('bf 5b 00'), bytes.fromhex('bf 5d 00'), bytes.fromhex('bf 5e 00'), bytes.fromhex('bf 07 7f')]
MARK = [bytes.fromhex('9f 25 7f'), bytes.fromhex('8f 25 00')]
# GS モード: ch16 をドラムのパートに (Use For Rhythm Part 40 1F 15 = 1)、Side Stick の Reverb / Chorus の送りは NRPN で 0
MARK_SETUP_GS = None   # gs() の後で作る


def sd90_dt1(addr, *data):
    """SD-90 自身の DT1 (機器番号 10、モデル 00 48、番地 4 バイト)"""
    body = list(addr) + list(data)
    return bytes([0xF0, 0x41, 0x10, 0x00, 0x48, 0x12] + body + [(128 - sum(body) % 128) % 128, 0xF7])


# ミキサー (Audio Common Mixer Free Edit 02 10 11 xx、SD90_Analysis/tools/sd90_dcprobe.py): MU1000 の S/PDIF (Digital) だけを通す。
# ユーザーがパネルで音量を 0 にしてあるが、触ってずれることがあるので測るたびに送る (2026-10-21、ユーザーの指示)
SD90_MIX = [sd90_dt1((0x02, 0x10, 0x00, 0x00), 100),    # Master Volume 100 (ユーザーの指示: DIGI / MASTER / REC は 100 で固定)
            sd90_dt1((0x02, 0x10, 0x00, 0x01), 100),    # Rec Vol 100
            sd90_dt1((0x02, 0x10, 0x11, 0x10), 100),    # Digital Vol 100
            sd90_dt1((0x02, 0x10, 0x00, 0x03), 0),      # Mixer Mute OFF
            sd90_dt1((0x02, 0x10, 0x11, 0x02), 1),      # Analog (MIC/GT) Mute ON
            sd90_dt1((0x02, 0x10, 0x11, 0x22), 1),      # Wave Mute ON
            sd90_dt1((0x02, 0x10, 0x11, 0x32), 1),      # Synth (INST) Mute ON
            sd90_dt1((0x02, 0x10, 0x11, 0x12), 0),      # Digital Mute OFF
            sd90_dt1((0x02, 0x10, 0x11, 0x11), 0),      # Digital Send 0 (AFX への送り)
            sd90_dt1((0x02, 0x10, 0x11, 0x43), 0)]      # AFX SW OFF (2026-10-22: AFX が入って Center Canceler が MU1000 の真ん中の音を消していた)


def sd90_mix():
    subprocess.run([f'{R}/local/bin/sysexio', SD90_PORT] + sum([[m.hex(' '), 'wait:60'] for m in SD90_MIX], []),
                   capture_output=True, check=True)


def xg(addr, *data):
    return bytes([0xf0, 0x43, 0x10, 0x4c, *addr, *data, 0xf7])


def vlq(n):
    out = [n & 0x7f]
    n >>= 7
    while n:
        out.insert(0, 0x80 | (n & 0x7f))
        n >>= 7
    return bytes(out)


def write_smf(events, path):
    trk, last = bytearray(b'\x00\xff\x51\x03\x07\xa1\x20'), 0          # 500000 us / 4 分 = 120 BPM、division 500 → 1 tick = 1 ms
    for t, m in sorted(events, key=lambda e: e[0]):
        tick = int(round(t * 1000))
        trk += vlq(tick - last)
        last = tick
        trk += (b'\xf0' + vlq(len(m) - 1) + m[1:]) if m[0] == 0xf0 else m
    trk += b'\x00\xff\x2f\x00'
    open(path, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 500) + b'MTrk' + struct.pack('>I', len(trk)) + trk)


def load(path):
    raw = subprocess.run(['ffmpeg', '-loglevel', 'error', '-i', path, '-ar', '32000', '-ac', '2', '-f', 'f32le', '-'], capture_output=True).stdout
    return np.frombuffer(raw, np.float32).reshape(-1, 2).astype(float)


def mark_start(a, before=0.02):
    x = np.abs(a).max(1)
    th = max(x.max() * 0.05, 1e-4)
    i = int(np.argmax(x > th))
    return a[max(0, i - int(before * 32000)):]


GS_RESET = bytes.fromhex('f0 41 10 42 12 40 00 7f 00 41 f7')


def gs(addr, v):
    body = list(addr) + [v]
    return bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + body + [(128 - sum(body) % 128) % 128, 0xF7])


MARK_SETUP_GS = [gs((0x40, 0x1F, 0x15), 1), bytes.fromhex('bf 5b 00'), bytes.fromhex('bf 5d 00'), bytes.fromhex('bf 07 7f'),
                 bytes.fromhex('bf 63 1d'), bytes.fromhex('bf 62 25'), bytes.fromhex('bf 06 00'),
                 bytes.fromhex('bf 63 1e'), bytes.fromhex('bf 62 25'), bytes.fromhex('bf 06 00')]


def run(name, events, secs, setup_wait=1.5, devs=('mu', 'sc'), reset=XG_ON):
    """events: リセット (既定 XG On) の後の [(秒, メッセージ)]。秒は MARK からの時刻。返す: {'mu': 配列, 'sc': 配列} (MARK の少し前から)。
    devs で片方だけ流せる (GS の試しは reset=GS_RESET)"""
    os.makedirs(OUT, exist_ok=True)
    if 'mu' in devs:
        sd90_mix()
    mark_setup = MARK_SETUP_GS if reset == GS_RESET else MARK_SETUP
    pre = [(0.0, reset)] + [(0.3 + 0.01 * k, m) for k, m in enumerate(mark_setup)]
    t0 = setup_wait
    body = [(t0 + t, m) for t, m in events if t < 0] + [(t0 + 0.6, MARK[0]), (t0 + 0.65, MARK[1])] + [(t0 + 1.0 + t, m) for t, m in events if t >= 0]
    body = [(max(0.4, t), m) for t, m in body]
    smf = f'{OUT}/{name}.mid'
    write_smf(pre + body, smf)
    total = t0 + 1.0 + secs + 1.0
    recs = {}
    procs = []
    for dev, inp in (('mu', MU_IN), ('sc', SC_IN)):
        if dev not in devs:
            continue
        path = f'{OUT}/{name}_{dev}.wav'
        recs[dev] = path
        p = subprocess.Popen([f'{R}/local/bin/audiorec', inp, str(total + 1), path], stdout=subprocess.PIPE, text=True)
        p.stdout.readline()                                  # "start" まで待つ
        procs.append(p)
    time.sleep(0.2)
    plays = [subprocess.Popen(['local/bin/smfplay', port, smf], cwd=R, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
             for dev, port in (('mu', MU_PORT), ('sc', SC_PORT)) if dev in devs]
    for p in plays + procs:
        p.communicate()
    out = {}
    for dev, path in recs.items():
        a = load(path)
        a = a[int((t0 + 0.6 - 0.3) * 32000):]                # 刺激の流し始めより前は捨てる (MARK の 0.3 秒前から)
        out[dev] = mark_start(a)
    return out
