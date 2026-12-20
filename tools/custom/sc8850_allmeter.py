#!/usr/bin/env python3
"""ALL 画面のメーターの棒をじかに描く (PART< と PART> を同時に押す画面。16-A / 32-AB / 32-CD / 64PART)。

0x2882bc(パート R4、レベル R5、ピーク R6) は、今の表示 (語 0x105ffd4: 0 が 16-A、1 が 32-AB、2 が 32-CD、3 が 64PART) で
1 パートの棒を描く。元の処理は毎回 32 段の割り算で次を計算する:
    n = 表示の段の数 (0x278018: 1, 2, 2, 4)、升 = (33 - n) / n           (32, 15, 15, 7)
    q = パート (32-CD では part - 32。表示の範囲の外なら何も描かない)
    下端 = 47 - (升 + 1) * (q / 16)、x = 49 + 6 * (q % 16)  (幅 5 ドット)
    下端 - 升 .. 下端 の行を消す。level >= 0 なら 下端 - level * 升 / 127 .. 下端 を塗り、ピークの行
    下端 - peak * 升 / 127 を描く (長方形の処理 0x273734 / 0x2736e4。これが液晶の書き換えの印の語 / dirty を立てる)
棒はどれもフレームバッファーの 1 バイトに収まる (x = 49 + 6k: バイト 8 + k のドット 1-5)。バイトの端まで届く横の範囲では、長方形の処理の
マスクは使わない下の 2 ビットも覆う (0x7f)。だから置き換えは 1 行に 1 バイトを 0x7f で書き、
行の位置とレベル -> 画素の換算は表から引く。64 パートの描き直しでは、棒 64 本を
長方形の呼び出し 192 回と割り算 256 回で描いていた (210,000 ステートのうち約 120,000)。

0x2882bc の頭の 6 命令は stub への跳びに変える (番地は空きのプールの語 0x288312 から作る。どの命令も
そこを読まない)。127 を超えるレベル、0-127 の外のピーク、3 を超える表示は元の
コードへ行く (stub が 6 命令を代わりに実行し、0x2882c8 へ続く)。R8-R14、MACH、MACL には触らない。

    local/venv/bin/python tools/custom/sc8850_allmeter.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
ENTRY, CONTINUE, POOL_WORD = 0x2882bc, 0x2882c8, 0x288312
ORIG_HEAD = bytes.fromhex('2fe6e77fd31b2fd62fc66d53')
VIEW_TABLE_LIT = 0x278018
STUB = 0x2b6680
TABLES = 0x2b6a00
VIEW, FB, DIRTY = 0x105ffd4, 0x10549f0, 0x105eeec
ROWS = (1, 2, 2, 4)
LO, HI, SUB = (0, 0, 32, 0), (16, 32, 64, 64), (0, 0, 32, 0)


def cell(v):
    return (33 - ROWS[v]) // ROWS[v]


def tables():
    """表の並び: +0 lo[4] +4 hi[4] +8 sub[4] +12 cell+1[4] +16 bottom[v*4+row] +32 px[v*128+level]."""
    t = bytes(LO) + bytes(HI) + bytes(SUB) + bytes(cell(v) + 1 for v in range(4))
    t += bytes(47 - (cell(v) + 1) * r if r < ROWS[v] else 0 for v in range(4) for r in range(4))
    t += bytes(level * cell(v) // 127 for v in range(4) for level in range(128))
    return t


def stub():
    a = Asm(STUB)
    # 先に確かめる: 速い道で行けると決まるまで何も書き換えない
    a.w += [0x655f, 0x666f]                 # exts.w r5,r5 ; exts.w r6,r6
    a.w += [0xe07f, 0x3507]                 # mov #127,r0 ; cmp/gt r0,r5        level > 127
    a.br(0x89, 'orig')
    a.w += [0x3606]                         # cmp/hi r0,r6                       peak > 127 または < 0
    a.br(0x89, 'orig')
    a.lit(1, VIEW)
    a.w += [0x6011, 0x600d, 0xe103, 0x3016]  # mov.w @r1,r0 ; extu.w r0,r0 ; mov #3,r1 ; cmp/hi r1,r0
    a.br(0x89, 'orig')
    a.w += [0x6703, 0x644f]                 # mov r0,r7 (view) ; exts.w r4,r4 (part)
    a.lit(3, TABLES)
    a.w += [0x013c, 0x611c, 0x3413]         # lo[v] ; cmp/ge r1,r4
    a.br(0x8b, 'ret')                       # part < lo: 何も描かない
    a.w += [0x7304, 0x013c, 0x611c, 0x3413]  # hi[v] ; cmp/ge r1,r4
    a.br(0x89, 'ret')                       # part >= hi: 何も描かない
    a.w += [0x7304, 0x013c, 0x611c, 0x3418]  # sub[v] ; sub r1,r4                q
    a.w += [0x7304, 0x023c, 0x622c]         # r2 = cell[v] + 1                  消す行の数
    a.w += [0x7304,                         # r3 = 下端の表
            0x6143, 0x4109, 0x4109,         # r1 = q >> 4                       段
            0x6073, 0x4008, 0x301c,         # r0 = v * 4 + row
            0x013c, 0x611c]                 # r1 = 下端の行
    a.w += [0x6013, 0x4008, 0x6303, 0x4300, 0x4308,   # r0 = 4b ; r3 = 32b
            0x3308, 0x3318,                 # r3 = 27b
            0x6043, 0xc90f, 0x7008, 0x330c]  # r3 += 8 + (q & 15)
    a.lit(1, FB)
    a.w += [0x313c]                         # r1 = 下端のバイト
    a.lit(3, TABLES + 32)
    a.w += [0x6073, 0x4018, 0x4001, 0x330c]  # r3 += v << 7                     その表示の画素の表
    a.w += [0x4511]                         # cmp/pz r5
    a.br(0x8b, 'nolevel')
    a.w += [0x6053, 0x053c, 0x655c, 0x7501]  # r5 = px[level] + 1                塗る行の数
    a.br(0xa0, 'peak')
    a.w += [0x0009]
    a.label('nolevel')
    a.w += [0xe500]                         # r5 = 0
    a.label('peak')
    a.w += [0x6063, 0x063c, 0x666c,         # r6 = px[peak]
            0x6713, 0xe080]                 # r7 = 下端のバイト ; r0 = ~0x7f
    a.label('clr')
    a.w += [0x6410, 0x2409, 0x2140, 0x71e5, 0x4210]   # *r1 &= r0 ; r1 -= 27 ; dt r2
    a.br(0x8b, 'clr')
    a.w += [0x2558]                         # tst r5,r5
    a.br(0x89, 'done')                      # level < 0: 升は消えたまま
    a.w += [0xe07f, 0x6173]                 # r0 = 0x7f ; r1 = 下端のバイト
    a.label('fill')
    a.w += [0x6410, 0x240b, 0x2140, 0x71e5, 0x4510]   # *r1 |= r0 ; r1 -= 27 ; dt r5
    a.br(0x8b, 'fill')
    a.w += [0x6463, 0x4408, 0x6143, 0x4100, 0x4108,   # r1 = 32 px(peak), r4 = 4 px(peak)
            0x3148, 0x3168,                 # r1 = 27 px(peak)
            0x6473, 0x3418,                 # r4 = 下端のバイト - r1
            0x6140, 0x210b, 0x2410]         # *r4 |= 0x7f                       ピークの行
    a.label('done')
    a.lit(1, DIRTY)
    a.w += [0xe001, 0x2101]                 # 液晶の書き換えの印 (dirty)
    a.label('ret')
    a.w += [0x000b, 0x0009]                 # rts ; nop
    a.label('orig')                         # 置き換えた 6 命令を代わりに実行し、0x2882c8 へ続く
    a.w += [0x2fe6, 0xe77f]                 # mov.l r14,@-r15 ; mov #127,r7
    a.lit(3, VIEW_TABLE_LIT)
    a.w += [0x2fd6, 0x2fc6, 0x6d53]         # mov.l r13,@-r15 ; mov.l r12,@-r15 ; mov r5,r13
    a.lit(0, CONTINUE)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    return a.finish()


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    assert rd(ENTRY, 12) == ORIG_HEAD, rd(ENTRY, 12).hex()
    assert rd(POOL_WORD, 2) == b'\xff\xff'
    assert rd(0x288330, 4) == VIEW_TABLE_LIT.to_bytes(4, 'big') and rd(VIEW_TABLE_LIT, 8) == bytes.fromhex('0001000200020004')
    disp = (POOL_WORD - (ENTRY + 4)) // 2
    hook = [0x9100 | disp, 0xe02b, 0x4028, 0x310c, 0x412b, 0x0009]   # mov.w @(pool),r1 ; mov #0x2b,r0 ; shll16 r0 ; add r0,r1 ; jmp @r1 ; nop
    code, t = stub(), tables()
    assert STUB + len(code) <= TABLES and STUB >> 16 == 0x2b and (STUB & 0xffff) < 0x8000
    return [(STUB - BASE, code), (TABLES - BASE, t), (POOL_WORD - BASE, (STUB & 0xffff).to_bytes(2, 'big')),
            (ENTRY - BASE, b''.join(x.to_bytes(2, 'big') for x in hook))]


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
