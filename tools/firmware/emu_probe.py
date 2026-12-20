#!/usr/bin/env python3
"""88EmuCli のエミュで SC-8850 のファームを中を見ずに (black box) 探る。試験はどれも、
音源を戻し (GS リセット、エフェクトなし)、パートを整え、試すメッセージを送り、基準の音を
鳴らす。その出力を、メッセージなしの同じ枠と比べる。エミュは
決定的なので、違いがあればファームがメッセージに反応したということ。

読み込んで使うモジュール。探りそのものは tools/firmware/sc8850_midi_probe.py を見る。
"""
import os
import struct
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import sys

import numpy as np
from scipy.io import wavfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401

import paths

SR = 32000
SLOT = 1.5          # 試験 1 つの秒 (1440 MIDI ティック = 48000 標本: どの枠も同じ升目に乗る)
OFFSET = 0.2012     # 描いた音は MIDI からこれだけ遅れる
CLI = paths.EMU_CLI
ROMS = paths.ROMS


def vlq(n):
    o = [n & 0x7F]
    n >>= 7
    while n:
        o.insert(0, (n & 0x7F) | 0x80)
        n >>= 7
    return bytes(o)


def roland(model, addr, data, cmd=0x12, dev=0x10):
    """Roland の DT1 (cmd 0x11 なら RQ1) を生のバイトで返す、F0 .. F7。"""
    s = sum(list(addr) + list(data))
    return bytes([0xF0, 0x41, dev]) + (bytes(model) if isinstance(model, (list, tuple, bytes)) else bytes([model])) + \
        bytes([cmd]) + bytes(addr) + bytes(data) + bytes([(128 - s % 128) % 128, 0xF7])


def gs(addr, data):
    return roland(0x42, addr, data)


def smf_event(msg):
    """生の MIDI メッセージ -> SMF のイベントの本体 (SysEx には長さを前に付ける)。"""
    if msg[0] == 0xF0:
        return bytes([0xF0]) + vlq(len(msg) - 1) + msg[1:]
    return msg


def normalize_state():
    """音源を決まった状態にする。エミュでも実機でも同じ (Swift の標本取りも同じものを送る、ToneSamplerRun.calibrate)。
    GS Reset。GS Reset が触らないものは明示して設定する (0C 10 00 システムのマスターチューンを中央に、16 パートすべてで
    40 4x 19 パートのスイッチをオン、40 4x 30-37 パネルの音色の変更を中央に。エミュでは GS Reset がこれらを戻すが)。
    リバーブ・コーラス・ディレイのレベルは 0 (乾いた出力、デジタルの無音)。"""
    msgs = [gs([0x40, 0, 0x7F], [0]), gs([0x0C, 0x10, 0x00], [0x00, 0x04, 0x00, 0x00])]
    for x in range(16):
        msgs.append(gs([0x40, 0x40 | x, 0x19], [0x01]))
        msgs += [gs([0x40, 0x40 | x, 0x30 + i], [0x40]) for i in range(8)]
    msgs += [gs([0x40, 1, a], [0]) for a in (0x33, 0x3A, 0x58)]
    return msgs


def base_setup(ch, msb=0, lsb=4, pc=0):
    return normalize_state() + \
        [bytes([0xB0 | ch, 0, msb]), bytes([0xB0 | ch, 32, lsb]), bytes([0xC0 | ch, pc])] + \
        [bytes([0xB0 | ch, cc, v]) for cc, v in ((91, 0), (93, 0), (94, 0))]


def render(tests, tmp):
    """tests: 辞書の並び {setup: [msgs], pre: [msgs] (試すメッセージ), basePre: [msgs]
    (代わりに基準の枠で送る), ch, key, vel, hold, during: [(dt, msg)]}。1 つにつき 2 枠: `pre` なしとあり。[(base, probe)] の音を返す。"""
    ev = []
    t = 1.0
    slots = []
    for test in tests:
        for with_msg in (False, True):
            ev += [(t, m) for m in test.get('setup', [])]
            # リセットが落ち着くまで 0.2 秒、次にメッセージ、次に音
            if with_msg:
                ev += [(t + 0.25, m) for m in test.get('pre', [])]
            else:
                ev += [(t + 0.25, m) for m in test.get('basePre', [])]      # 基準の枠と探りの枠で共通に送るもの
            on = t + 0.35
            ch, key = test['ch'], test['key']
            ev.append((on, bytes([0x90 | ch, key, test.get('vel', 100)])))
            for dt, m in test.get('during', []):
                if with_msg:
                    ev.append((on + dt, m))
            ev.append((on + test.get('hold', 0.6), bytes([0x80 | ch, key, 0])))
            ev.append((t + SLOT - 0.05, bytes([0xB0 | ch, 120, 0])))
            slots.append(on)
            t += SLOT
    ev.sort(key=lambda e: e[0])
    body, last = b'', 0
    for tt, m in ev:
        tk = int(round(tt * 960))
        body += vlq(tk - last) + smf_event(m)
        last = tk
    body += b'\x00\xff\x2f\x00'
    fd, mid = tempfile.mkstemp(suffix='.mid', dir=tmp)
    os.close(fd)
    wav = mid[:-4] + '.wav'
    open(mid, 'wb').write(b'MThd' + struct.pack('>IHHH', 6, 0, 1, 480) + b'MTrk' + struct.pack('>I', len(body)) + body)
    subprocess.run([CLI, '--rom-dir', ROMS, '--device', 'sc8850', '--reset', 'gs', '--sample-rate', str(SR), '--bits', '32',
                    '--limiter', 'off', '--overwrite', '--quiet', '--tail-ms', '300', '--output', wav, mid],
                   check=True, capture_output=True)
    sr, x = wavfile.read(wav)
    os.remove(wav)
    os.remove(mid)
    x = x.astype(np.float64)
    segs = [x[int((on + OFFSET - 0.01) * SR):int((on + OFFSET + SLOT - 0.45) * SR)] for on in slots]
    return [(segs[2 * i], segs[2 * i + 1]) for i in range(len(tests))]


def features(x):
    """レベル (dB)、左右の釣り合い (dB R-L)、スペクトルの重心 (Hz)、音高 (Hz、自己相関)、
    最初の 0.2 秒に対する 0.5 秒後のレベル (エンベロープ)。"""
    if np.abs(x).max() == 0:
        return None
    m = x.mean(axis=1)
    lv = lambda s: 10 * np.log10(np.mean(s ** 2) + 1e-30)
    head = x[:int(0.2 * SR)]
    spec = np.abs(np.fft.rfft(m[:8192] * np.hanning(min(8192, len(m)))[:len(m[:8192])], 8192))
    f = np.fft.rfftfreq(8192, 1 / SR)
    cen = float((spec * f).sum() / (spec.sum() + 1e-30))
    seg = m[int(0.05 * SR):int(0.25 * SR)]
    ac = np.correlate(seg, seg, 'full')[len(seg) - 1:]
    lo, hi = int(SR / 2000), int(SR / 40)
    lag = lo + int(np.argmax(ac[lo:hi])) if len(ac) > hi else 0
    return {'levelDb': lv(x), 'balanceDb': lv(x[:, 1]) - lv(x[:, 0]), 'centroid': cen,
            'pitchHz': SR / lag if lag else 0.0, 'envDb': lv(x[int(0.5 * SR):int(0.7 * SR)]) - lv(head)}


def compare(base, probe):
    """何が変わったか: ビットまで同じなら None、そうでなければ特徴の差。"""
    if base.shape == probe.shape and np.array_equal(base, probe):
        return None
    fb, fp = features(base), features(probe)
    if fb is None or fp is None:
        return {'silent': fp is None, 'baseSilent': fb is None}
    cents = 1200 * np.log2(fp['pitchHz'] / fb['pitchHz']) if fb['pitchHz'] and fp['pitchHz'] else 0.0
    return {'level': round(fp['levelDb'] - fb['levelDb'], 2), 'balance': round(fp['balanceDb'] - fb['balanceDb'], 2),
            'centroid': round(fp['centroid'] / max(fb['centroid'], 1), 3), 'cents': round(float(cents), 1),
            'envelope': round(fp['envDb'] - fb['envDb'], 2)}


def run(tests, jobs=8, batch=40):
    tmp = tempfile.mkdtemp()
    batches = [tests[i:i + batch] for i in range(0, len(tests), batch)]
    out = []
    with ThreadPoolExecutor(jobs) as ex:
        for res in ex.map(lambda b: render(b, tmp), batches):
            out += [compare(b, p) for b, p in res]
    return out
