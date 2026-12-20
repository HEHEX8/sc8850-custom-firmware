#!/usr/bin/env python3
"""SC-8850 のファームを中から調べる (ホワイトボックス / white-box): local のドライバー
(local/xptrace、gearmulator の 88lib に 2 つの XP 音源チップへの書き込みの鉤 (hook) を足したもの) で基板を 88lib の上に動かし、
ファームがボイスに書く値を読む。データ・フラッシュのバイトは音と音の間に変えられるので、
音色のパラメーターのバイトの意味は、それが動かすレジスターとしてじかに現れる。

ライブラリーのモジュール。実験は tools/rom/sc8850_tone_decode.py を見る。

レジスターの単位 (xpLib、custom_chips/xp):
  pitch      log2、1 オクターブ 16384。再生の比 1 は 0x38000
  tvfF       同じ対数の目盛り。Chamberlin の SVF の係数 decodePitch(v) << 2 (Q19)
  tvfQ       SVF の減衰、Q19 (0x80000 = 1.0)
  amp        線形。ampMod との積 ((amp >> 3) * (ampMod >> 4) >> 8) -> tvaGain (Q15)
"""
import os
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import paths

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..')
DRIVER = os.path.join(ROOT, 'local', 'gearmulator', 'temp', 'b88', 'source', 'ronaldo', '88emu', 'xptrace')
ROMS = paths.ROMS
WAVE = os.path.join(ROOT, 'local', 'rom', 'stock', 'sc8850_wave.bin')
SR = 32000
TONES, TONE_SIZE, PARTIALS = 0x100, 256, (0x24, 0x92)


def hexs(b):
    return ' '.join(f'{x:02x}' for x in b)


def gs(addr, data):
    s = sum(list(addr) + list(data))
    return bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + list(addr) + list(data) + [(128 - s % 128) % 128, 0xF7])


def normalize_state():
    """tools/firmware/emu_probe.py と同じく: GS リセット、マスター・チューンは中央、パートはオン、トーン・モディファイは中央、
    エフェクトのレベルは 0。"""
    msgs = [gs([0x40, 0, 0x7F], [0]), gs([0x0C, 0x10, 0x00], [0x00, 0x04, 0x00, 0x00])]
    for x in range(16):
        msgs.append(gs([0x40, 0x40 | x, 0x19], [0x01]))
        msgs += [gs([0x40, 0x40 | x, 0x30 + i], [0x40]) for i in range(8)]
    msgs += [gs([0x40, 1, a], [0]) for a in (0x33, 0x3A, 0x58)]
    return msgs


class Script:
    def __init__(self):
        self.lines = []

    def midi(self, b):
        self.lines.append('midi ' + hexs(b))

    def wait(self, seconds):
        self.lines.append(f'wait {int(round(seconds * SR))}')

    def rompatch(self, addr, data):
        """基板が起動する前にデータ ROM を変える (ファームは要るものを写す)。"""
        n = sum(1 for l in self.lines if l.startswith('rompatch'))     # 与えた順に当てる
        self.lines.insert(n, f'rompatch {addr:x} ' + hexs(data))

    def progpatch(self, addr, data):
        """基板が起動する前にプログラム ROM を変える (ドラム・キットの表はそこにある)。"""
        n = sum(1 for l in self.lines if l.startswith(('rompatch', 'progpatch')))
        self.lines.insert(n, f'progpatch {addr:x} ' + hexs(data))

    def poke(self, addr, data):
        self.lines.append(f'poke {addr:x} ' + hexs(data))

    def mark(self, text):
        self.lines.append('mark ' + text)

    def snap(self, every):
        self.lines.append(f'snap {every}')

    def writes(self, on):
        self.lines.append(f'writes {1 if on else 0}')

    def reset(self):
        for m in normalize_state():
            self.midi(m)
        self.wait(0.3)

    def program(self, ch, msb, lsb, pc):
        self.midi(bytes([0xB0 | ch, 0, msb]))
        self.midi(bytes([0xB0 | ch, 32, lsb]))
        self.midi(bytes([0xC0 | ch, pc]))
        for cc in (91, 93, 94):
            self.midi(bytes([0xB0 | ch, cc, 0]))
        self.wait(0.05)

    def note(self, ch, key, vel, hold, tail, label):
        self.mark(label)
        self.midi(bytes([0x90 | ch, key, vel]))
        self.wait(hold)
        self.mark(label + ' off')
        self.midi(bytes([0x80 | ch, key, 0]))
        self.wait(tail)
        self.mark(label + ' end')


def run(script, audio=False):
    """(区間, 音) を返す: 区間 = {ラベル: {'writes': [(t, chip, bank, voice, value)],
    'snaps': {(chip, voice): 配列の行 [t, pitch, tvfF, tvfQ, amp, ampMod, tvaGain, mix0, mix1,
    waveControl, filterConfig, sampleCurrent]}, 'on': t, 'off': t, 'end': t}}。時刻は標本の単位。"""
    tmp = tempfile.mkdtemp()
    tr, wav = os.path.join(tmp, 't.trace'), os.path.join(tmp, 't.raw')
    args = [DRIVER, ROMS, WAVE, tr] + ([wav] if audio else [])
    subprocess.run(args, input='\n'.join(script.lines) + '\n', text=True, check=True, capture_output=True)
    segs, cur = {}, None
    with open(tr) as f:
        for line in f:
            if line.startswith('#'):
                _, t, _, label = line.rstrip('\n').split(' ', 3)
                t = int(t)
                if label.endswith(' off'):
                    segs[label[:-4]]['off'] = t
                elif label.endswith(' end'):
                    segs[label[:-4]]['end'] = t
                    cur = None
                else:
                    cur = segs.setdefault(label, {'writes': [], 'snaps': {}, 'on': t})
                continue
            if cur is None:
                continue
            p = line.split()
            if p[0] == 'S':
                row = [int(p[1])] + [int(x, 16) for x in p[4:]]
                cur['snaps'].setdefault((int(p[2]), int(p[3])), []).append(row)
            else:
                cur['writes'].append((int(p[0]), int(p[1]), int(p[2], 16), int(p[3]), int(p[4], 16)))
    for s in segs.values():
        s['snaps'] = {k: np.array(v, dtype=np.int64) for k, v in s['snaps'].items()}
    a = None
    if audio:
        a = np.fromfile(wav, np.float32).reshape(-1, 2)
    os.remove(tr)
    if audio:
        os.remove(wav)
    return segs, a


def run_many(scripts, jobs=8):
    with ThreadPoolExecutor(jobs) as ex:
        return list(ex.map(run, scripts))


def partial_addr(record, index):
    return TONES + record * TONE_SIZE + PARTIALS[index]


# レジスターの値 -> 物理量
def pitch_ratio(v):
    return 2.0 ** ((np.asarray(v, float) - 0x38000) / 16384)


def svf_coef(v):
    """decodePitch(v) << 2 を浮動小数の係数に (Q19 -> 1.0)。"""
    v = np.asarray(v, float)
    return np.where(v > 0, 2.0 ** ((v - 0x38000) / 16384) * 0x10000 * 4 / (1 << 19), 0.0)


def svf_cutoff_hz(v):
    f = np.clip(svf_coef(v), 0, 2)
    return SR / np.pi * np.arcsin(f / 2)


def amp_db(amp, ampmod):
    """チップが作る積 amp x ampMod のレベル (tvaGain の目標、Q15)、dB。"""
    g = ((np.asarray(amp) >> 3) * (np.asarray(ampmod) >> 4) >> 8 >> 4) / 32768.0
    return 20 * np.log10(np.maximum(g, 1e-9))


def envelope(seg, bank, voice=None):
    """ファームが書くソフトウェアのエンベロープ (100 Hz): ノート・オンからの秒と値の組を、
    1 つのボイス (既定: ノート・オンの後に最初に書かれたボイス) の
    1 つのレジスターのバンク (0x1500 amp、0x1200 pitch、0x1300 tvfF、0x1100 tvfQ、0x1400 ampMod) について返す。"""
    w = [x for x in seg['writes'] if x[2] == bank and x[0] >= seg['on']]
    if not w:
        return np.zeros(0), np.zeros(0)
    if voice is None:
        voice = (w[0][1], w[0][3])
    w = [x for x in w if (x[1], x[3]) == voice]
    t = np.array([(x[0] - seg['on']) / SR for x in w])
    v = np.array([x[4] & ~1 for x in w], dtype=np.int64)
    return t, v
