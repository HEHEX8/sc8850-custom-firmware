#!/usr/bin/env python3
"""調べる版 (2026-10-18): USB のサブ MCU との起動時の挨拶と USB の事象を DRAM に記録する。ウォッチドッグの再起動の後に
本体 → PC が通らなくなる件 (3〜4 割) の原因を探す。PEEK (30 0A) で読む (tools/firmware/sc8850_usblog_read.py)。

記録 RING 0x107a000: +0 件数 (ロング)、+16 から 8 B ずつ (時刻 ms = @0xfffff004、種類、値)。起動の消去 0x220c48 が毎回 0 にする
(この範囲は usbflash の COMMIT の RAMCODE と重なるが、COMMIT の後は再起動するので構わない)。種類:
  1 USB の事象 (受信の表 0x2505b4 の 0 番 = 事象のバイト。0x00 On Line、0x01 Off Line)
  2 起動時の挨拶で 0x27605e が返したバイト (FB / FC / FD = 今のプログラムのまま / FE = 送ってほしい / FF)
  3 送り込み 0x275e24 の後の 0x0105cbe0 (USB のタスクの起動時)
差し込み: 0x27605e の頭を写しへ飛ぶ形に、USB のタスクのリテラル 0x276314 (0x275e24) と表 0x2505b4 の 0 番 (0x275f5a) を踏み台へ。

    local/venv/bin/python tools/custom/sc8850_usblog.py IN.bin OUT.bin      (検査和も直す)
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2d3000, 0x2d3400
RING, CAP = 0x107a000, 1024
READB, TASK_LIT, UPLOAD, RESULT = 0x27605e, 0x276314, 0x275e24, 0x105cbe0
EVT_TABLE, EVT_ORIG, EVT_CODES = 0x2505b4, 0x275f5a, 0x2505f4
MBOX_IN = 0x580000

SRC = f'''
; ---- 0x27605e の写し (タグ 0 のバイトを待って返す) + 記録 (種類 2)
readb:      sts.l   pr,@-r15
            mov     #1,r6
            mov.l   #{MBOX_IN:#x},r5
            mov.w   #0xf0,r7
rb_l:       mov.b   @(1,r5),r0
            extu.b  r0,r4
            mov     r4,r3
            tst     r6,r3
            bt      rb_l
            mov.b   @r5,r1
            tst     r7,r4
            bf/s    rb_l
            extu.b  r1,r1
            mov     r1,r3
            mov.l   r1,@-r15
            bsr     logw
            mov     #2,r2
            mov.l   @r15+,r0
            lds.l   @r15+,pr
            rts
            nop

; ---- USB のタスクの起動時の送り込み + 結果の記録 (種類 3)
upl:        sts.l   pr,@-r15
            mov.l   #{UPLOAD:#x},r0
            jsr     @r0
            nop
            mov.l   #{RESULT:#x},r0
            mov.l   @r0,r3
            bsr     logw
            mov     #3,r2
            lds.l   @r15+,pr
            rts
            nop

; ---- 事象 (受信の割り込みの中、r0-r7 は積まれている): バイトを読んで記録 (種類 1)、元の表で振り分ける
evt:        mov.l   #{MBOX_IN:#x},r2
            mov.b   @r2,r6
            extu.b  r6,r6
            sts.l   pr,@-r15
            mov     r6,r3
            bsr     logw
            mov     #1,r2
            lds.l   @r15+,pr
            mov.l   #{EVT_CODES:#x},r0
            mov     r6,r3
            shll2   r3
            mov.l   @(r0,r3),r3
            jmp     @r3
            nop

; ---- r2 = 種類、r3 = 値 (r0 r4 r5 を使う)
logw:       mov.l   #{RING:#x},r5
            mov.l   @r5,r0
            mov.w   #{CAP},r4
            cmp/hs  r4,r0
            bt      lw_end
            add     #1,r0
            mov.l   r0,@r5
            add     #-1,r0
            shll2   r0
            shll    r0
            add     #16,r0
            add     r0,r5
            mov.l   #0xfffff004,r4
            mov.l   @r4,r4
            mov.l   r4,@r5
            mov     r2,r0
            mov.b   r0,@(4,r5)
            mov     r3,r0
            mov.b   r0,@(5,r5)
lw_end:     rts
            nop
            .pool
'''


def image_patches(img):
    code, lab = SA.assemble(ORG, SRC)
    assert ORG + len(code) <= LIMIT
    assert all(b == 0xff for b in img[ORG - BASE:ORG - BASE + len(code)]), 'usblog area not free'
    assert img[TASK_LIT - BASE:TASK_LIT - BASE + 4] == struct.pack('>I', UPLOAD)
    assert img[EVT_TABLE - BASE:EVT_TABLE - BASE + 4] == struct.pack('>I', EVT_ORIG)
    assert img[READB - BASE:READB - BASE + 2] == b'\xe6\x01'
    jump, _ = SA.assemble(READB, f'''
            mov.l   #{lab["readb"]:#x},r0
            jmp     @r0
            nop
            .pool
''')
    assert len(jump) <= 28
    return [(ORG - BASE, code), (READB - BASE, jump), (TASK_LIT - BASE, struct.pack('>I', lab['upl'])),
            (EVT_TABLE - BASE, struct.pack('>I', lab['evt']))]


def fix_checksum(img):
    n = len(img) // 2
    s = sum(struct.unpack(f'>{n - 1}H', img[:-2])) & 0xffff
    img[-2:] = struct.pack('>H', s)
    return img


if __name__ == '__main__':
    img = bytearray(open(sys.argv[1], 'rb').read())
    for o, d in image_patches(bytes(img)):
        img[o:o + len(d)] = d
    open(sys.argv[2], 'wb').write(fix_checksum(img))
