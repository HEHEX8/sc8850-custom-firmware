#!/usr/bin/env python3
"""レベル・回数の出力 (tools/custom/sc8850_meterout.py、第 93 回) を USB の Part A で実機で確かめる。
  meter          パート A01-A04 で和音 (オルガン、ベロシティー 127 / 100 / 64、ピアノ 127)、続いて 30 0E 00: 64 のレベル
                 (演奏画面のパート 1-4 の棒の高さと合うはず)
  push [n] [s]   30 0E 00 n、s 秒聞き、30 0E 00 00: 1 秒あたりのメーターのメッセージ数 (n = 2 で 20、1 で 40)
  counts         30 0F 00: 電源投入からの USB の 5 ms 待ちと DIN の Buffer Full の警告の回数
    local/venv/bin/python tools/hwtest/sc8850_hwtest_meterout.py meter|push|counts [args]
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402

METER, COUNTS = 14, 15
GSR = bytes.fromhex('f04110421240007f0041f7')
CHORD = [bytes([0xc0 | c, p]) for c, p in ((0, 16), (1, 16), (2, 16), (3, 0))] + \
        [bytes([0x90 | c, 60, v]) for c, v in ((0, 127), (1, 100), (2, 64), (3, 127))]


def setup():
    """GS リセット、落ち着くまで 1 秒、そのあと和音 (リセットの直後に送ると実機は捨てる)。"""
    H.talk([GSR], listen=1.0)
    H.talk(CHORD, listen=0.3)


OFF = [bytes([0xb0 | c, 123, 0]) for c in range(4)]


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'meter'
    if cmd == 'meter':
        setup()
        rep = H.talk([H.dt1(METER)], listen=1.0)
        H.talk(OFF, listen=0.1)
        for c, p in rep:
            if c == METER:
                for port in range(4):
                    print('ABCD'[port], ' '.join(f'{v:3d}' for v in p[16 * port:16 * port + 16]))
    elif cmd == 'push':
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 2
        s = float(sys.argv[3]) if len(sys.argv) > 3 else 3.0
        setup()
        rep = H.talk([H.dt1(METER, bytes([n]))], listen=s)
        H.talk(OFF + [H.dt1(METER, b'\x00')], listen=0.3)
        got = [p for c, p in rep if c == METER]
        print(f'n = {n}: 約 {s:g} 秒でメーターのメッセージ {len(got)} 個 (1 秒に {len(got) / s:.1f}、期待 {40 / n:.0f})')
    elif cmd == 'counts':
        for c, p in H.talk([H.dt1(COUNTS)], listen=1.0):  # CoreMIDI は入力の最初の約 0.45 秒を遅れて渡す
            if c == COUNTS:
                print(f'USB の 5 ms 待ち {H.unsept(p[0:5])}、DIN の Buffer Full の警告 {H.unsept(p[5:10])}')
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
