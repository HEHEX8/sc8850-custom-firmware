#!/usr/bin/env python3
"""内蔵 RAM の割り振りを変える (2026-12-19、Build 0171、開発版、案 A)。

ユーザー: 「RAM が少なすぎて両方入らないって話だったと思うけど、めっちゃ工夫したらどうにかなったりしない？」→「やってみて」。
調べ: local/analysis/other_tasks/README.md の「内蔵 RAM の取り合いを洗い直す」。

servram の像 (0xfffff374-0xfffff840) のうち、g47cc (底のパートを返す、0xfffff52c) と p716c (PRON の 0x2070c4-0x2072f4) の 658 B を
  1. SERV の枠のループ (servtight の slot2、元はフラッシュ 0x2d1c00) を内蔵 RAM の番地で組み直したもの (400 B)
  2. PRON の前半の関数 0x2070c4 の写し (p716c の時間の約 55 %)。中の bsr 0x20716c は jsr (フラッシュの 0x20716c) に書き直す
に入れ替える。g47cc はフラッシュ 0x2d5c00 に置き、関数表の欄をそこへ向ける。0x20716c はフラッシュの元の関数で動く。
    入れるとき: MODS_RAMSWAP=1 (既定では入れない。実機で SERV の 1 巡は −3 % だが、発音の遅れが増えた: 和音 32 音 +1.2 ms、
    奪い取り 32 音 +3 ms、空き 32 音 +2.6 ms。g47cc をフラッシュに出したのが奪い取りに効いている見込み)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_servram as SR  # noqa: E402
import sc8850_servtight as ST  # noqa: E402
import sc8850_stealbatch as SB  # noqa: E402

BASE = 0x200000
G47CC_FLASH, G47CC_LIMIT = 0x2d5c00, 0x2d5c80     # 空きフラッシュ (blitfast 0x2d5a00-0x2d5c00 の後ろ)
F0C4, F0C4_END, F716C = 0x2070c4, 0x20716c, 0x20716c
F0C4_SHA = None
F0C4_LITS = dict(l1=0x2071a8, l2=0x2071ac, l3=0x2071b0, l4=0x2071b4, l5=0x2071b8)

# 0x2070c4 の写し (命令は元と同じ並び。bsr 0x20716c だけを mov.l + jsr @r1 にした: r1 はこの関数では使わない)
F0C4_SRC = """
f0c4:   mov.l   r14,@-r15
        mov.l   r13,@-r15
        mov.l   r12,@-r15
        mov.l   r11,@-r15
        sts.l   pr,@-r15
        mov.l   #0x{l1:x},r3
        jsr     @r3
        mov     r4,r14
        mov.l   #0x{l2:x},r2
        jsr     @r2
        mov     r0,r12
        mov.l   #0x{l3:x},r3
        jsr     @r3
        mov     r14,r4
        mov.l   #0x{l4:x},r2
        jsr     @r2
        nop
        mov.l   #0x{l5:x},r3
        jsr     @r3
        mov     r14,r4
        mov.w   #0xff0f,r2
        stc     sr,r0
        and     r2,r0
        or      #0x70,r0
        ldc     r0,sr
        mov     #8,r11
        mov.w   #596,r0
        mov.l   @(r0,r14),r4
        mov     r4,r13
        tst     r13,r13
        bt/s    out
        mov     #0,r14
lp:     mov     #32,r0
        mov.b   @(r0,r13),r2
        tst     r2,r2
        bt      out
        mov.b   r14,@(r0,r13)
        mov.l   @r13,r4
        tst     r4,r4
        bt      l120
l114:   mov     r14,r0
        mov.b   r0,@(1,r4)
        mov.w   #260,r0
        mov.l   @(r0,r4),r4
        tst     r4,r4
        bf      l114
l120:   mov.w   #0xff0f,r2
        stc     sr,r0
        and     r2,r0
        ldc     r0,sr
        mov     r14,r5
        mov     r12,r4
l12c:   mov.w   r14,@r4
        add     #2,r5
        add     #2,r4
        exts.w  r5,r3
        mov.w   r14,@r4
        cmp/ge  r11,r3
        bf/s    l12c
        add     #2,r4
        mov.l   #0x{f716c:x},r1
        jsr     @r1
        mov.l   @r13,r4
        mov.w   #0xff0f,r2
        stc     sr,r0
        and     r2,r0
        or      #0x70,r0
        ldc     r0,sr
        mov     #32,r0
        mov.b   @(r0,r13),r3
        tst     r3,r3
        bf      out
        mov.l   @(16,r13),r13
        tst     r13,r13
        bf      lp
out:    mov.w   #0xff0f,r3
        stc     sr,r0
        and     r3,r0
        ldc     r0,sr
        lds.l   @r15+,pr
        mov.l   @r15+,r11
        mov.l   @r15+,r12
        mov.l   @r15+,r13
        rts
        mov.l   @r15+,r14
        .pool
"""


def f0c4(org, img):
    rd = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
    v = {k: rd(a) for k, a in F0C4_LITS.items()}
    # l5 は pronfast が 0x97c0 の写し (フラッシュ 0x2d1000) に替えている
    assert v == dict(l1=0xfa8c, l2=0x2ab0, l3=0xb92c, l4=0x2b38, l5=v['l5']) and v['l5'] in (0x97c0, 0x2d1000), {k: hex(x) for k, x in v.items()}
    stock = open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    assert img[F0C4 - BASE:F0C4_END - BASE] == stock[F0C4 - BASE:F0C4_END - BASE], '0x2070c4 の命令がほかの改造で変わっている'
    assert img[0x2071a2 - BASE:0x2071a8 - BASE] == bytes.fromhex('ff0f02540104')
    code, _ = SA.assemble(org, F0C4_SRC.format(f716c=F716C, **v))
    return code


def apply(out, su, img):
    """out (sc8850_mods の書き込みの一覧) を書き換える。su: servram が像を組んだ元、img: 純正の像。"""
    _, where = SR.ram_image(bytes(su))
    lo, hi = where['g47cc'], where['get2048e2']
    assert where['p716c'] > lo and SR.P716C and SR.STEAL_BATCH
    # p716c の 2 つの跳び口を外す (フラッシュの元の関数に戻す)
    out[:] = [(a, d) for a, d in out if not (a in SR.P716C_ENTRIES and len(d) == 12)]
    tmp = bytearray(img)
    for a, d in out:
        tmp[a - BASE:a - BASE + len(d)] = d
    # 枠のループ (内蔵 RAM の頭から)
    tmp[ST.SLOT2_CALLER - BASE:ST.SLOT2_CALLER - BASE + 4] = ST.SLOT2_FN.to_bytes(4, 'big')   # (build_slot2 は元の呼び先を確かめる)
    code2, lab2 = ST.build_slot2(bytes(tmp), org=lo)
    at = lo + ((len(code2) + 3) & ~3)
    code3 = f0c4(at, bytes(tmp))
    end = at + len(code3)
    assert end <= hi, (hex(end), hex(hi))
    blob = code2 + bytes(at - lo - len(code2)) + code3
    blob += bytes(hi - lo - len(blob))
    # g47cc をフラッシュへ
    assert all(b == 0xff for b in tmp[G47CC_FLASH - BASE:G47CC_LIMIT - BASE])
    g = SB.g47cc(G47CC_FLASH, where['sb_flag'])
    assert len(g) <= G47CC_LIMIT - G47CC_FLASH

    def splice(addr, data):
        k = [i for i, (a2, d2) in enumerate(out) if a2 <= addr and addr + len(data) <= a2 + len(d2)]
        assert len(k) == 1, hex(addr)
        a2, d2 = out[k[0]]
        out[k[0]] = (a2, d2[:addr - a2] + data + d2[addr - a2 + len(data):])

    splice(SR.IMAGE + (lo - SR.RAM_LO), blob)                               # 起動時に写す像
    splice(ST.SLOT2_CALLER, lab2['slot'].to_bytes(4, 'big'))                 # 1 巡の枠 → 内蔵 RAM の枠のループ
    slot = [a for a, d in out if SR.POINTER_TABLE[0] <= a < SR.POINTER_TABLE[1] and d == lo.to_bytes(4, 'big')]
    assert len(slot) == 1, slot
    splice(slot[0], G47CC_FLASH.to_bytes(4, 'big'))                          # 関数表の欄 → フラッシュの g47cc
    out.append((G47CC_FLASH, g))
    assert F0C4 % 4 == 0
    out.append((F0C4, bytes.fromhex('d001402b00090009') + at.to_bytes(4, 'big')))   # フラッシュの 0x2070c4 の頭 → 内蔵 RAM の写し
    return dict(slot2=lo, f0c4=at, end=end, room=hi)
