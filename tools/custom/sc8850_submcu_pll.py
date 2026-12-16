#!/usr/bin/env python3
"""**使わない** (実機の Build 0075 で電源投入でも USB が立ち上がらなくなった、local/builds/build75/README.md)。
調べる版 (2026-10-18): USB のサブ MCU が USB を立ち上げる直前 (main の 0x05e2、JSR 0x05f5 の前) の PLL のレジスター
FSC ($6c、bit 7 = ロック)、FSM1 ($6d)、FSM2 ($6e)、FSD ($6f) と USBC ($13) を事象で SH へ送る (sc8850_usblog.py が記録)。
ウォッチドッグの再起動では、サブ MCU は本当のリセットではなく INT0 (ゲート・アレイ 0x3a の bit 0) で PLL を 0 にしてから
内蔵 ROM のローダー 0x8090 へ跳ぶ。そのあと PLL がロックしないまま USB を使い始めていないかを見る。

送り方: 印 0x1f のあと、5 つの値を上位 4 ビット・下位 4 ビットの順に。4 ビットの値 n は SH の表の読み捨ての番号へ:
n = 0〜14 → 0x02 + n、n = 15 → 0x12 (0x00 / 0x01 / 0x11 と 0x20 以上を避ける)。
足すコードはサブ MCU の像 0x2100- (0 の空き)、事象を積む補助 0x2000 は sc8850_submcu_trace.py と同じ。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbmidi as UM  # noqa: E402

PUSH = (0x2000, bytes.fromhex('8d580198 48a90020 270c68a8 60'.replace(' ', '')))
# nib: A の下位 4 ビットを番号にして積む
NIB = (0x2140, bytes.fromhex('290f c90f d004 a912 8003 18 6902 200020 60'.replace(' ', '')))   # 15 → 0x12、ほかは + 2
REGS = [0x6c, 0x6d, 0x6e, 0x6f, 0x13]


def code():
    h = 'a91f 200020'                          # 印
    for r in REGS:
        h += f'a5{r:02x} 4a 4a 4a 4a 204021'    # 上位 4 ビット
        h += f'a5{r:02x} 204021'                # 下位 4 ビット
    h += '20f505 58 4ce605'                     # 元の続き: JSR $05f5、CLI、→ 0x05e6 (BRA $05f3)
    return bytes.fromhex(h.replace(' ', ''))


def image_patches(img):
    sub = img[UM.IMG_OFF:UM.IMG_OFF + 0x8000]
    assert sub[0x05e2:0x05e6] == bytes.fromhex('20f50558'), 'main の最後が純正と違う'
    out = [(UM.IMG_OFF + 0x05e2, bytes.fromhex('4c0021ea')), (UM.IMG_OFF + 0x2100, code()), (UM.IMG_OFF + NIB[0], NIB[1])]
    if sub[PUSH[0]:PUSH[0] + len(PUSH[1])] != PUSH[1]:
        out.append((UM.IMG_OFF + PUSH[0], PUSH[1]))
    return out


if __name__ == '__main__':
    import sc8850_usblog as L
    img = bytearray(open(sys.argv[1], 'rb').read())
    for o, d in image_patches(bytes(img)):
        img[o:o + len(d)] = d
    open(sys.argv[2], 'wb').write(L.fix_checksum(img))
