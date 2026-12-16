#!/usr/bin/env python3
"""SERV の枠の処理のうち、結果が変わらないものを飛ばす (2026-10-21、ユーザー: 「賭けに出よう」。実機は未試験)。

SERV は 100 Hz ごとに 256 枠 (0x80 バイトずつ) を回り (0x21f588)、音のある枠は +28 からの 68 B を作業場所 0x1004c7a へ写し入れ、
内蔵 ROM の 0xc338 (状態 1) / 0xc8e6 (それ以外) で計算して書き戻す。写し入れる 68 B が次の形 (条件 B) のとき、計算は何も変えない:
  +0 = 0000ffff、+4 = ffff0000、+8 / +12 = 0、+16 の上位の語 = 0、+56 = 0、+60 = ffffffff  (オフセットは枠の +28 から)
確かめたこと (local/analysis/latency_tuning/servnoop.py): 7 曲 約 64 万回の枠の処理で、条件 B は 23〜57 %、そのうち書き戻しの値・XP・ほかの RAM を
変えた回は 0 (割り込みの書き込みは除く)。作業場所を使う内蔵 ROM の関数 15 個はすべて 0xc338 / 0xc8e6 の配下で、ボイスの計算からは届かない。
条件 B の処理が毎回書く 0x1004c74-0x1004c79 は、同じ処理の中だけで使う一時置き場 (読むのは配下の関数だけで、使う前に書き直す)。

飛ばし方: 枠のループの頭の跳び先 (fastcopy の SLOT_STUB、定数 0x21f5b0) を置き換える。割り込みを止めて状態のバイト (+2) を読み直し、
  0 → 0x21f60e (元どおり: 割り込みを許して次の枠へ)
  条件 B → 0x21f60a (元のループの「印 +1 を 0 にし、割り込みを許して次の枠へ」。処理した枠の終わりと同じ状態になる)
  それ以外 → 0x21f5b6 (元どおり処理する、r0 = 状態)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2de700, 0x2de800            # 空きフラッシュ (servram の部分コピー 0x2de600- の後ろ、bootretry 0x2de800- の前)
STUB_LITERAL = 0x21f5b0                    # 枠のループの頭の跳び先 (fastcopy が SLOT_STUB 0x2b4180 を入れている)
TO_IDLE, TO_SKIP, TO_RUN = 0x21f60e, 0x21f60a, 0x21f5b6

SRC = f"""
st:     mov.w   #0xff0f,r3
        stc     sr,r0
        and     r3,r0
        or      #0x70,r0
        ldc     r0,sr               ; 割り込みを止めて
        mov.b   @(2,r14),r0         ; 状態を読み直す
        extu.b  r0,r0
        cmp/eq  #0,r0
        bt      idle
        mov     r14,r1
        add     #28,r1              ; 写し入れる 68 B (4 の倍数の番地)
        mov.l   @r1,r2
        mov.l   #0x0000ffff,r3
        cmp/eq  r3,r2
        bf      run
        mov.l   @(4,r1),r2
        mov.l   #0xffff0000,r3
        cmp/eq  r3,r2
        bf      run
        mov.l   @(8,r1),r2
        tst     r2,r2
        bf      run
        mov.l   @(12,r1),r2
        tst     r2,r2
        bf      run
        mov.l   @(16,r1),r2
        shlr16  r2
        tst     r2,r2
        bf      run
        mov.l   @(56,r1),r2
        tst     r2,r2
        bf      run
        mov.l   @(60,r1),r2
        mov     #-1,r3
        cmp/eq  r3,r2
        bf      run
        mov.l   #0x{TO_SKIP:x},r3   ; 変化のない枠: 印を 0 にし、割り込みを許して次の枠へ
        jmp     @r3
        nop
idle:   mov.l   #0x{TO_IDLE:x},r3
        jmp     @r3
        nop
run:    mov.l   #0x{TO_RUN:x},r3    ; r0 = 状態
        jmp     @r3
        nop
"""


def code():
    c, _ = SA.assemble(ORG, SRC)
    assert ORG + len(c) <= LIMIT
    return c


def image_patches(img=None):
    if img is not None:
        assert all(b == 0xff for b in img[ORG - BASE:LIMIT - BASE]), 'not free'
    return [(ORG - BASE, code()), (STUB_LITERAL - BASE, ORG.to_bytes(4, 'big'))]
