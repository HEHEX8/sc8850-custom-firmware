#!/usr/bin/env python3
"""DAM-G70 の SMF 仕様書の補足 (SC-8850 の資料で書いたもの) を 03-SC-R5 の RQ1 で確かめる。

    local/venv/bin/python local/analysis/dam_spec_r5/rq.py [試験名 ...]

03-SC-R5 は取り込み基板の DIN Out 1 (ポート A) / Out 2 (ポート B) で受け、返事は MIDI In 1 に出る。
試験ごとに sysexio を 1 回だけ起動する (命令ごとに起動し直さない)。
"""
import os
import re
import subprocess
import sys

R = os.path.abspath(__file__).split('/local/')[0]
OUT = {'A': '03-SC-R5 Capture MIDI Out 1', 'B': '03-SC-R5 Capture MIDI Out 2'}
IN = '03-SC-R5 Capture MIDI In'
GS = 'dt1:40 00 7f:00'
MODE = 'f0 41 10 42 12 00 00 7f 00 01 f7'


def run(port, cmds):
    """命令の列を送り、返ってきた DT1 を (番地, 値の列) で返す"""
    seq = []
    for c in cmds:
        seq += [c, 'wait:120']
    p = subprocess.run([f'{R}/local/bin/sysexio', '--from', IN, OUT[port]] + seq + ['listen:1.0'],
                       capture_output=True, text=True, timeout=60)
    got = []
    for line in p.stdout.splitlines():
        m = re.search(r' IN .*DT1 ([0-9A-F ]{8}) = ([0-9A-F ]+)$', line)
        if m:
            got.append((m.group(1), m.group(2).strip()))
    return got


def show(title, got):
    print(f'## {title}')
    for a, v in got:
        print(f'  {a} = {v}')


# 変える値: (番地, 値, 名前)
DIRTY = [('40 1a 15', '02', 'A11 USE FOR RHYTHM PART'), ('40 11 19', '00', 'A1 PART LEVEL'),
         ('40 41 19', '00', 'A1 40 4x 19'), ('40 4a 01', '02', 'A11 TONE MAP-0'),
         ('40 01 33', '00', 'REVERB LEVEL'), ('40 41 20', '00', 'A1 EQ ON/OFF'), ('40 41 22', '01', 'A1 EFX ASSIGN')]
READ = [f'rq1:{a}:1' for a, _, _ in DIRTY]


def t_reset():
    """GS リセットとシステム・モード 00 で、それぞれ何が既定値に戻るか"""
    dirty = [f'dt1:{a}:{v}' for a, v, _ in DIRTY]
    show('変えた直後', run('A', [MODE, 'wait:300', GS, 'wait:300'] + dirty + READ))
    show('GS リセットの後', run('A', dirty + [GS, 'wait:300'] + READ))
    show('システム・モード 00 の後', run('A', dirty + [MODE, 'wait:300'] + READ))


def t_mode2():
    """システム・モード 01 (SC-88 の MODE-2) を受けたらどうなるか。最後にモード 00 で戻す"""
    show('モード 01 の後 (A11 を 02 にしてから)', run('A', [GS, 'wait:300', 'dt1:40 1a 15:02',
         'f0 41 10 42 12 00 00 7f 01 00 f7', 'wait:500', 'rq1:40 1a 15:1', 'rq1:40 00 04:1', 'rq1:40 4a 01:1']))
    show('ポート B から読む (モード 01 のまま)', run('B', ['rq1:40 11 19:1', 'rq1:40 10 15:1']))
    show('モード 00 で戻した後', run('A', [MODE, 'wait:300', 'rq1:40 1a 15:1', 'rq1:40 00 04:1']))


def t_portb():
    """ポート B の 40 xx xx は B のパートを指すか"""
    run('A', [MODE, 'wait:300'])
    show('ポート B から B1 の PART LEVEL を 33 にして B から読む', run('B', ['dt1:40 11 19:33', 'rq1:40 11 19:1']))
    show('ポート A から A1 の PART LEVEL を読む', run('A', ['rq1:40 11 19:1']))


def t_cc():
    """CC71〜74・CC91・93・94 と NRPN が、パートのどの値に入るか (40 1x 30〜37 = TONE MODIFY 1〜8)"""
    base = [GS, 'wait:300']
    rd = ['rq1:40 11 30:8', 'rq1:40 11 21:2', 'rq1:40 11 2c:1']
    show('リセット直後', run('A', base + rd))
    show('CC71=70 CC72=20 CC73=30 CC74=10 の後', run('A', base + ['b0 47 70', 'b0 48 20', 'b0 49 30', 'b0 4a 10'] + rd))
    show('NRPN 01 20 = 10、01 21 = 70、01 63 = 30、01 66 = 20 の後', run('A', base + [
        'b0 63 01 b0 62 20 b0 06 10', 'b0 63 01 b0 62 21 b0 06 70',
        'b0 63 01 b0 62 63 b0 06 30', 'b0 63 01 b0 62 66 b0 06 20', 'b0 65 7f b0 64 7f'] + rd))
    show('CC91=11 CC93=22 CC94=55 の後', run('A', base + ['b0 5b 11', 'b0 5d 22', 'b0 5e 55'] + rd))


def t_drum():
    """同じポートで MAP2 にした 2 パート (A11・A12) は、ドラムセットを共有するか"""
    show('A11・A12 を MAP2、A11 = PC 25、A12 = PC 0 の後 (A12 を後に)', run('A', [GS, 'wait:300',
         'dt1:40 1a 15:02', 'dt1:40 1b 15:02', 'ca 19', 'cb 00',
         'rq1:40 1a 00:2', 'rq1:40 1b 00:2', 'rq1:41 00 00:12', 'rq1:41 10 00:12']))
    show('A11 だけ MAP2、A11 = PC 25 の後', run('A', [GS, 'wait:300', 'dt1:40 1a 15:02', 'ca 19',
         'rq1:40 1a 00:2', 'rq1:41 00 00:12', 'rq1:41 10 00:12']))
    show('A12 の NRPN 1C 26 (鍵 38 の左右) = 01 の後、MAP2 の鍵 38 の左右', run('A', [GS, 'wait:300',
         'dt1:40 1a 15:02', 'dt1:40 1b 15:02', 'bb 63 1c bb 62 26 bb 06 01', 'rq1:41 14 26:1', 'rq1:41 04 26:1']))


def t_map0():
    """バンク下 00 / 送らないときの音色表と、各パートの 40 4x 00〜01"""
    show('GS リセット後の TONE MAP NUMBER / TONE MAP-0 (A1・A10・A16)', run('A', [GS, 'wait:300',
         'rq1:40 41 00:2', 'rq1:40 40 00:2', 'rq1:40 4f 00:2']))


TESTS = {'reset': t_reset, 'mode2': t_mode2, 'portb': t_portb, 'cc': t_cc, 'drum': t_drum, 'map0': t_map0}

if __name__ == '__main__':
    for n in sys.argv[1:] or TESTS:
        TESTS[n]()
    run('A', [MODE, 'wait:300', GS, 'wait:300'])
