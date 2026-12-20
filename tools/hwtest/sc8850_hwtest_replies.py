#!/usr/bin/env python3
"""SC-8850 自身の MIDI 出力が要る実機の確かめ (第 70 回)。local/bin/sysexio を通す (tools/hwtest/sysexio.swift:
本体の USB "Part A" へ送り、SC-8850 のどの出口から返ってきたものも出す。Roland の DT1 は読み解く)。

    local/venv/bin/python tools/hwtest/sc8850_hwtest_replies.py probe      本体が RQ1 に答えるか、どのポートで答えるか
    local/venv/bin/python tools/hwtest/sc8850_hwtest_replies.py assign     #17 / #27: Use For Rhythm Part やドラムセットの後の Assign Mode
    local/venv/bin/python tools/hwtest/sc8850_hwtest_replies.py panel      #28 / #29: パネルで [DEC]+[INC] を押す間、180 秒聞く

assign、パート 1 (40 11 14 / 15) とパート 10 (40 10 14):
  1. パート 1 の Assign Mode = 2 (FULL-MULTI)、読み返す                              -> 02
  2. パート 1 の Use For Rhythm Part = OFF (40 11 15 00)、Assign Mode を読む         -> 純正は 01 (#17)、Build 0008 から 02
  3. パート 10 の Assign Mode = 2、そのあと ch 10 に Program Change 0 (ドラムセット)、読む -> 01 か 00 (#27: セットを選ぶと戻る。
     まだ直していない)
panel: 本体を下の画面にして、それぞれの項目で [DEC] と [INC] を同時に押す (本体がその項目を送る):
  #28 DRUM 画面、カーソルは Set: 純正はドラムパートのセットでなく 40 11 00 (パート A01 自身の音色: バンク、プログラム) を送る
  #29 EDIT ALL の M.Tune (40 00 00、4 バイト) と U.INST のタブの 8 項目: 説明書では送るとあるが、純正は何も送らない
  (ほかの項目、例えば Part Level を対照に: これは必ず出る)
"""
import os
import subprocess
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
TOOL = os.path.join(ROOT, 'local', 'bin', 'sysexio')
GS_RESET = 'F0 41 10 42 12 40 00 7F 00 41 F7'


def run(*args):
    if not os.path.exists(TOOL):
        subprocess.run(['swiftc', '-O', os.path.join(ROOT, 'tools', 'hwtest', 'sysexio.swift'), '-o', TOOL], check=True)
    subprocess.run([TOOL, 'Part A', *args])


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ''
    if what == 'probe':
        run('# RQ1 Master Volume (40 00 04): DT1 40 00 04 = 7F が来るはず', 'rq1:400004:1',
            '# RQ1 パート 1 の Part Level (40 11 19): 64 が来るはず', 'rq1:401119:1', 'listen:2')
    elif what == 'assign':
        run('# GS reset', GS_RESET, 'wait:600',
            '# 1. パート 1 の Assign Mode = 2', 'dt1:401114:02', 'wait:200', 'rq1:401114:1', 'wait:300',
            '# 2. パート 1 の Use For Rhythm Part = OFF -> Assign Mode は? (純正 01 = #17、直した版 02)', 'dt1:401115:00', 'wait:200', 'rq1:401114:1', 'wait:300',
            '# 3. パート 10 の Assign Mode = 2、ch 10 に Program Change -> Assign Mode は? (#27: 01 / 00)', 'dt1:401014:02', 'wait:200',
            'C9 00', 'wait:300', 'rq1:401014:1', 'wait:300', '# GS reset', GS_RESET, 'listen:2')
    elif what == 'panel':
        print(__doc__.split('panel: ')[1])
        run('listen:180')
    else:
        print(__doc__)


if __name__ == '__main__':
    main()
