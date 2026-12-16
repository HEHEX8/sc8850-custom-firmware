#!/usr/bin/env python3
"""03-SC-R5 の XG の効き方の前提を確かめる (#10 / #31〜#33 の結果を読む前に)。1 区間 = 1 項目、区間ごとに XG On からやり直す。

    local/venv/bin/python local/analysis/oldmodel_bugs/xg_premise.py

  1 基準: XG On、ch1 の C4
  2 1 バイトの書き込み: 08 00 08 = +12 (Note Shift) → C5 なら効く
  3 2 バイトの書き込み: 08 00 07 = 00 4C (Part Mode, Note Shift)
  4 バルク・ダンプの形 (F0 43 00 4C 長さ 08 00 00 + 41 バイト + 検査和): Note Shift +12 を含む
  5 ドラム・セットアップ 1 の鍵 36 Pitch Coarse +63 (30 24 00 7F)、ch10 のキック
  6 #10: CC0 = 126、CC32 = 0、PC 56 の後に ch1 の C4、RQ1 で 40 11 00 (GS の音色番号) を読む
"""
import os
import subprocess

R = os.path.abspath(__file__).split('/local/')[0]
HERE = os.path.dirname(os.path.abspath(__file__))
OUT, INP, REC = '03-SC-R5 Capture MIDI Out 1', '03-SC-R5 Capture MIDI In', '03-SC-R5 Capture'
XG_ON = 'f0 43 10 4c 00 00 7e 00 f7'
GS = 'f0 41 10 42 12 40 00 7f 00 41 f7'


def xg(*b):
    return 'f0 43 10 4c ' + ' '.join(f'{x:02x}' for x in b) + ' f7'


def bulk(addr, data):
    body = [len(data) >> 7, len(data) & 0x7f] + list(addr) + list(data)
    cs = (-sum(body)) & 0x7f
    return 'f0 43 00 4c ' + ' '.join(f'{x:02x}' for x in body + [cs]) + ' f7'


PART = [0x00, 0, 0, 0, 0, 1, 1, 0, 0x4c, 0x40, 0x40, 0x40, 0x00, 0x7f, 0x7f, 0x00, 0x40, 0x7f, 0x40, 0x28, 0x00, 0x40, 0x40, 0x40,
        0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x40, 0x0a, 0, 0, 0x40, 0x40, 0x40, 0x0a, 0, 0]
C4 = ['90 3c 64', 'wait:700', '80 3c 00', 'wait:500']
KICK = ['99 24 6e', 'wait:200', '89 24 00', 'wait:300'] * 2

seq = []
for item in ([], [xg(0x08, 0, 0x08, 0x4c)], [xg(0x08, 0, 0x07, 0x00, 0x4c)], [bulk([0x08, 0, 0], PART)]):
    seq += [XG_ON, 'wait:300'] + item + ['wait:200'] + C4
seq += [XG_ON, 'wait:300'] + KICK + [xg(0x30, 0x24, 0x00, 0x7f), 'wait:200'] + KICK
seq += [XG_ON, 'wait:300', 'b0 00 7e', 'b0 20 00', 'c0 38', 'wait:300', 'rq1:40 11 00:2', 'wait:300'] + C4
seq += [GS, 'wait:300']
rec = f'{HERE}/rec/xg_premise_r5.wav'
os.makedirs(f'{HERE}/rec', exist_ok=True)
r = subprocess.Popen([f'{R}/local/bin/audiorec', REC, '16', rec], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
p = subprocess.run([f'{R}/local/bin/sysexio', '--from', INP, OUT] + seq + ['listen:1'], capture_output=True, text=True)
r.wait()
print('\n'.join(x for x in p.stdout.splitlines() if ' IN ' in x))
print(rec)
