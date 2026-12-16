#!/usr/bin/env python3
"""実機の液晶のフレームバッファー (0x10549f0、1 行 27 バイト、1 バイト 6 ドット = ビット 7〜2) の左上を peek (命令 10) で読み、
上限が効いているとき規格の表示が反転するかを確かめる (第 117 回、Build 0153)。最後に上限なし・GS リセットに戻す。
    local/venv/bin/python local/analysis/mapcap_ext/hw_lcd.py"""
import os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools')); sys.path.insert(0, os.path.join(ROOT, 'tools', 'firmware'))
import toolpath  # noqa: F401
import sc8850_usbflash_send as H
PEEK = 10
FB = 0x10549f0
MODES = {'GS': 'f0 41 10 42 12 40 00 7f 00 41 f7', 'GM1': 'f0 7e 7f 09 01 f7',
         'GM2': 'f0 7e 7f 09 03 f7', 'XG': 'f0 43 10 4c 00 00 7e 00 f7'}
CAP = {'55': 1, '88': 2, '88pro': 3, '8850': 4}
def mapset(v):
    return H.dt1(0x11, bytes([v]))
def peek_bytes(addrs):
    out = []
    for i in range(0, len(addrs), 6):   # 返事が大きくならないように 6 個ずつ
        rep = H.talk([H.dt1(PEEK, b''.join(bytes([1]) + H.sept(a, 5) for a in addrs[i:i + 6]))], listen=0.5)
        p = [p for c, p in rep if c == PEEK][0]
        out += [H.unsept(p[5 * k:5 * k + 5]) & 0xff for k in range(len(p) // 5)]
    return out
def screen():
    rows = []
    for y in range(9, 19):
        b = peek_bytes([FB + y * 27 + k for k in range(4)])
        rows.append(''.join(''.join('#' if (v >> (7 - r)) & 1 else '.' for r in range(6)) for v in b))
    return rows
if __name__ == '__main__':
    for name, cap, mode in [('GS、上限 55', '55', 'GS'), ('GS、上限なし', '8850', 'GS'), ('GM1、上限 88Pro', '88pro', 'GM1'),
                            ('GM2、上限 55', '55', 'GM2'), ('XG、上限 55', '55', 'XG')]:
        H.talk([mapset(CAP[cap]), bytes.fromhex(MODES[mode])], listen=0.2, gap_ms=300)
        time.sleep(1.5)
        rows = screen()
        black = sum(r[:18].count('#') for r in rows[2:9]) / (7 * 18)
        print(f'== {name}: 左上の黒の割合 {black:.2f}')
        for r in rows: print('   ' + r)
    H.talk([mapset(4), bytes.fromhex(MODES['GS'])], listen=0.2, gap_ms=300)
