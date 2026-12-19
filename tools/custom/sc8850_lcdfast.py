#!/usr/bin/env python3
"""液晶の絵を送る前の写しを内蔵 ROM の写しで (2026-12-19、Build 0167、開発版)。

ユーザー: 「では SERV 以外のものを今度は詰める」。調べ: local/analysis/other_tasks/README.md。
MAIN の液晶への転送 0x274012 (定数 0x2748c0 から、lcdoff・起動画面の stub も元をここで呼ぶ) は、液晶の DMA が終わっていれば
裏の絵 0x10549f0 を送り元 0x10550b0 へ 1,728 B (432 ロング) 写してから DMA を始める (0x273fde)。元の写しはフラッシュの 3 ロングずつのループ
(0x27403a-0x274050、1 ロング 約 22 ステート)。これを内蔵 ROM の 16 ロングの写し 0x796 (1 ロング 11.2 ステート、r0 / r3 だけを使い、
rts の遅延枠で積みから r3 を戻す) の 27 回に替える。割り込みは元と同じく許したまま (内蔵 ROM の写しは r0 と積みしか使わず、割り込まれても困らない)。
元の 0x274012 は葉の関数なので、jsr の前に pr を積み、0x273fde へ跳ぶときに戻す
(最初の版は pr を壊し、最後の rts が写しのループへ戻って積みが送り元まで流れ、エミュの起動の途中で番地の誤りで止まった)。写しの後は元と同じく 0x273fde へ
(0x273fde から先は r4 / r5 / r6 / r0 / r2 / r3 を作り直すので、ループの後のレジスターの値は要らない)。

    外すとき: MODS_NO_LCDFAST=1
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
HOOK = 0x274032                      # mov r7,r4 (写しのループの準備の頭)
HOOK_ORIG = bytes.fromhex('6473d61cd51b97277403626634722522750462662522')   # 0x274032-0x274048
SEND = 0x273fde                      # 写しの後の続き (液晶の命令と DMA)
SRC, DST, LONGS = 0x10549f0, 0x10550b0, 432   # 1,728 B (元のループは r4 を 3 ずつ 432 まで、DMA の長さ 0x6c0 と同じ)
ORG, LIMIT = 0x2d5600, 0x2d5680      # 空きフラッシュ (bugfix の 0x2d5300〜0x2d5600 の後ろ、notefix 0x2d6000 の前。どの改造の置き場でもない)

CODE = """
copy:   sts.l   pr,@-r15            ; 元の 0x274012 は葉の関数で、最後の rts は呼び手の pr で戻る。jsr で壊すので積む
        mov.l   #0x{dst:x},r1
        mov.l   #0x{src:x},r2
        mov.w   #{n},r4
        mov.l   #0x796,r5
cloop:  jsr     @r5                 ; 16 ロング (r2 + 60 .. r2 から r1 へ)
        mov.l   r5,@-r15            ; 写しは rts の遅延枠でこれを r3 へ戻す
        add     #64,r1
        dt      r4
        bf/s    cloop
        add     #64,r2
        mov.l   #0x{send:x},r0
        jmp     @r0
        lds.l   @r15+,pr
        .pool
"""


def image_patches(img):
    assert img[HOOK - BASE:HOOK - BASE + len(HOOK_ORIG)] == HOOK_ORIG, 'lcd flush loop'
    assert all(b == 0xff for b in img[ORG - BASE:LIMIT - BASE]), 'not free'
    assert LONGS % 16 == 0
    code, _ = SA.assemble(ORG, CODE.format(dst=DST, src=SRC, n=LONGS // 16, send=SEND))
    assert ORG + len(code) <= LIMIT
    # 0x274032: mov.l @(定数),r0 / jmp @r0 / nop / 定数 (0x274038、4 の倍数)
    hook = bytes.fromhex('d001402b0009') + ORG.to_bytes(4, 'big')
    assert (HOOK + 6) % 4 == 0
    return [(ORG - BASE, code), (HOOK - BASE, hook)]


if __name__ == '__main__':
    img = open(sys.argv[1], 'rb').read()
    for o, d in image_patches(img):
        print(f'{BASE + o:06x} {d.hex()}')
