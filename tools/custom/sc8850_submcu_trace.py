#!/usr/bin/env python3
"""調べる版 (2026-10-18): USB のサブ MCU に途中経過を事象として SH へ送らせる (SH 側は sc8850_usblog.py が全部の事象のバイトを記録)。
ウォッチドッグの再起動の後にサブ MCU が「構成済み」(状態 5) にならない件で、どこまで進むかを見る。

SH の事象の表 0x2505f4 は 0x00〜0x1f の 32 項目で、0x00 / 0x01 / 0x11 以外は読み捨て (0x20 以上は表の外で SH が飛ぶ)。送る番号:
  0x02 + r      SETUP の要求 (振り分け 0x0694、r = bRequest $ab、0〜12。13 以上は 0x0f)
  0x12 + 状態   USB リセット 0x0b1d に入ったとき ($a9 & 7)
  0x1a          SOF の武装 0x0ea1
  0x1f          武装の後の最初の SOF ($c8 が 0 → 1、次の SOF で状態 5 と事象 0x00)
事象は 0x0c27 (A = 種類 0、$0158 = 値) で積む。足すコードはサブ MCU の像 0x2000- (0 の空き)。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbmidi as UM  # noqa: E402

CODE = {
    0x2000: '8d5801 98 48 a900 20270c 68 a8 60',               # push: 値 A を事象として積む (Y を保つ)
    0x2010: 'a5a9 2907 18 6912 200020 a5a9 c905 4c210b',       # USB リセット (状態は下位 3 ビット: 表の外を指さない)
    0x2030: '12 a5ab c90d 9002 a90d 18 6902 200020 32 a5ab 12 4c9906',   # SETUP の要求 (T を使う元の手順をそのまま)
    0x2050: '3c00c8 a91a 200020 4ca40e',                       # 武装
    0x2060: '3c01c8 a91f 200020 4cc50e',                       # 最初の SOF
}
HOOKS = {0x0b1d: ('a5a9c905', '4c1020ea'), 0x0696: ('a5ab12', '4c3020'),
         0x0ea1: ('3c00c8', '4c5020'), 0x0ec2: ('3c01c8', '4c6020')}


def image_patches(img):
    out = []
    sub = img[UM.IMG_OFF:UM.IMG_OFF + 0x8000]
    for a, (old, new) in HOOKS.items():
        assert sub[a:a + len(old) // 2] == bytes.fromhex(old), hex(a)
        out.append((UM.IMG_OFF + a, bytes.fromhex(new)))
    for a, h in CODE.items():
        d = bytes.fromhex(h.replace(' ', ''))
        assert all(b == 0 for b in sub[a:a + len(d)])
        out.append((UM.IMG_OFF + a, d))
    return out


if __name__ == '__main__':
    import sc8850_usblog as L
    img = bytearray(open(sys.argv[1], 'rb').read())
    for o, d in image_patches(bytes(img)):
        img[o:o + len(d)] = d
    open(sys.argv[2], 'wb').write(L.fix_checksum(img))
