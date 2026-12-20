#!/usr/bin/env python3
"""SH の速くする改造をまとめて当てる (tools/custom/sc8850_fastcopy.py: SERV の状態のコピーと空きの枠、
tools/custom/sc8850_fastparam.py: パラメーターの読み取りと範囲の switch を表で振り分ける)。xptrace の progpatch の行で出すか、
プログラム ROM の像に当てる。使う空きのフラッシュ: 0x2b4000-0x2b41bf と 0x2b8000-0x2d0a6f。

    local/venv/bin/python tools/custom/sc8850_speedup.py --lines > patch.txt
    local/venv/bin/python tools/custom/sc8850_speedup.py IN.bin OUT.bin
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_fastcopy as FC  # noqa: E402
import sc8850_fastparam as FP  # noqa: E402

BASE = 0x200000


def patches(img):
    """プログラム ROM の像に当てる [(バスの番地, バイト列)] (パラメーターの表はその像の上でたどる)。"""
    out = [(BASE + off, data) for off, data in FC.image_patches()]
    fp, _ = FP.build(bytearray(img))
    out += fp
    for a, d in out:     # 空きの場所は、入力の像で本当に空いていなければならない
        if 0x2b4000 <= a < 0x2e0000:
            assert all(b == 0xff for b in img[a - BASE:a - BASE + len(d)]), f'{a:x} が空いていない'
    return out


def apply(img):
    img = bytearray(img)
    for a, d in patches(img):
        img[a - BASE:a - BASE + len(d)] = d
    return img


if __name__ == '__main__':
    if sys.argv[1:2] == ['--lines']:
        img = FP.rom()
        for a, d in patches(img):
            for k in range(0, len(d), 64):
                print(f'progpatch {a - BASE + k:x} ' + ' '.join(f'{b:02x}' for b in d[k:k + 64]))
    else:
        src, dst = sys.argv[1:3]
        open(dst, 'wb').write(apply(open(src, 'rb').read()))
