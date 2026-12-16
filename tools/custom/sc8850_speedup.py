#!/usr/bin/env python3
"""All SH speed-ups together (tools/custom/sc8850_fastcopy.py: SERV state copies and idle slots;
tools/custom/sc8850_fastparam.py: table dispatch for the parameter read / range switches), as xptrace progpatch
lines or applied to a program ROM image. Free flash used: 0x2b4000-0x2b41bf and 0x2b8000-0x2d0a6f.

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
    """[(bus address, bytes)] for a program ROM image (the param tables are walked on that image)."""
    out = [(BASE + off, data) for off, data in FC.image_patches()]
    fp, _ = FP.build(bytearray(img))
    out += fp
    for a, d in out:     # the free areas must really be free in the input image
        if 0x2b4000 <= a < 0x2e0000:
            assert all(b == 0xff for b in img[a - BASE:a - BASE + len(d)]), f'{a:x} not free'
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
