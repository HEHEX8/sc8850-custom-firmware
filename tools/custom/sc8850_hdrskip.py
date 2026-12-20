#!/usr/bin/env python3
"""ALL の画面の題は、変わったときだけ描き直す。

0x2890a4 は ALL の画面の題の行 (16 文字の Patch Name、パラメーター 118-133 = RAM 0x1000604、既定は "- SOUND
Canvas -") を大きなフォントで描く: 検査つきのパラメーターの読み 16 回とビットマップの転送 0x27380c で、約 184,000
ステート。画面全体を描くとき (ほかの呼び手 31 か所) のほかに、メッセージ 4 と 7 (定期的、1 秒に数回: 0x28825a、
戻り番地 0x28827a。0x288600、戻り番地 0x288620) が、文字は変わらないのに毎回描き直す: その画面での
MAIN の時間のいちばん大きな部分 (64 パートを鳴らして 30 %)。

替えた手順は、題が読むとおりの 16 文字の名前 (0x296d52、パラメーター 118-133) と、
フレーム・バッファーの題の行 (0-11。題が描くのは行 0-9) をまとめてハッシュする。描くたびにそのハッシュを持つ (語 0x105ee96 /
0x105ee9e。電源投入時の設定の後はほかのコードが書かない DEBUG MAIN の数のバイト)。2 つの定期の
場所から同じハッシュ (同じ文字、その後題の域は触られていない) で呼ばれたら、描かずに戻る。ALL の画面で
窓 (pop-up) が閉じると題の域は消えたままになり、この定期の描き直しに頼る: フレーム・バッファーのハッシュが変わるので、
前と同じく描き戻される。

0x2890a4 の最初の 6 命令を、つなぎ (stub) への跳びに替える (番地は空きのプールの語 0x2891c6 から作る)。
つなぎはその 6 命令をやり直し、0x2890b0 へ続ける。

    local/venv/bin/python tools/custom/sc8850_hdrskip.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
ENTRY, CONTINUE, POOL_WORD = 0x2890a4, 0x2890b0, 0x2891c6
ORIG_HEAD = bytes.fromhex('2fe6e700d64ae501d34a2fd6')
LIT_R6, LIT_R3 = 0x2782e4, 0x29caf6
STUB = 0x2b6e00
THUNK = 0x2b6f00
READ_PARAM = 0x296d52           # パラメーターの値 (r4 id、r5 SubNum。題は 118-133 を -1 で読む)
FB = 0x10549f0
FB_LONGS = 81                   # フレーム・バッファーの行 0-11 (題が使うのは行 0-9)
NAME = 0x1000604
HASH_HI, HASH_LO = 0x105ee96, 0x105ee9e     # HASH_LO = HASH_HI + 8
PERIODIC = (0x28827a, 0x288620)


def stub():
    a = Asm(STUB)
    a.w += [0x4f22, 0x2f86, 0x2f96, 0x2fa6]   # push pr, r8, r9, r10
    a.w += [0xe876, 0xe900]                 # r8 = 118 (名前の最初のパラメーター) ; r9 = 0
    a.label('name')
    a.w += [0x6483]                         # mov r8,r4
    a.lit(0, READ_PARAM)
    a.w += [0x400b, 0xe5ff, 0x600c]         # jsr @r0 ; mov #-1,r5 ; extu.b r0,r0
    a.w += [0x4904] * 5 + [0x390c, 0x7801]  # rotl r9 x 5 ; add r0,r9 ; add #1,r8
    a.lit(0, 134)
    a.w += [0x3803]                         # cmp/ge r0,r8
    a.br(0x8b, 'name')

    def fb_hash(tag):                       # r0 = フレーム・バッファーの題の行のハッシュ
        a.lit(1, FB)
        a.w += [0xe200 | FB_LONGS, 0xe000]  # mov #longs,r2 ; mov #0,r0
        a.label(tag)
        a.w += [0x6316] + [0x4004] * 5 + [0x303c, 0x4210]   # mov.l @r1+,r3 ; rotl r0 x 5 ; add r3,r0 ; dt r2
        a.br(0x8b, tag)
        a.w += [0x209a]                     # xor r9,r0        名前のハッシュと

    fb_hash('fa')
    a.w += [0x6a03]                         # mov r0,r10
    a.lit(4, HASH_HI)
    a.w += [0x6541, 0x4528, 0x8544, 0x600d, 0x205b, 0x30a0]   # 持っていたハッシュ ; cmp/eq r10,r0
    a.br(0x8b, 'draw')
    a.w += [0x51f3]                         # mov.l @(12,r15),r1   呼び手
    a.lit(2, PERIODIC[0])
    a.w += [0x3120]
    a.br(0x89, 'out')                       # 定期の呼び出しで、題も画面も変わらない: 飛ばす
    a.lit(2, PERIODIC[1])
    a.w += [0x3120]
    a.br(0x89, 'out')
    a.label('draw')
    a.lit(0, THUNK)
    a.w += [0x400b, 0x0009]                 # jsr THUNK (元の描画、ここへ戻る)
    fb_hash('fb')
    a.lit(4, HASH_HI)
    a.w += [0x8144, 0x4029, 0x2401]         # 蓄える: 下の語、次に上の語
    a.label('out')
    a.w += [0x6af6, 0x69f6, 0x68f6, 0x4f26, 0x000b, 0x0009]   # pop r10, r9, r8, pr ; rts
    return a.finish()


def thunk():
    """置き換えた 6 命令、その後に 0x2890b0 からの元のもの (PR を保存する: 戻り先は
    この中継 (thunk) の呼び手)。"""
    a = Asm(THUNK)
    a.w += [0x2fe6, 0xe700]                 # mov.l r14,@-r15 ; mov #0,r7
    a.lit(6, LIT_R6)
    a.w += [0xe501]                         # mov #1,r5
    a.lit(3, LIT_R3)
    a.w += [0x2fd6]                         # mov.l r13,@-r15
    a.lit(0, CONTINUE)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop
    return a.finish()


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    assert rd(ENTRY, 12) == ORIG_HEAD, rd(ENTRY, 12).hex()
    assert rd(POOL_WORD, 2) == b'\xff\xff'
    assert rd(0x2891d4, 4) == LIT_R6.to_bytes(4, 'big') and rd(0x2891d8, 4) == LIT_R3.to_bytes(4, 'big')
    disp = (POOL_WORD - (ENTRY + 4)) // 2
    assert 0 <= disp < 256
    hook = [0x9100 | disp, 0xe02b, 0x4028, 0x310c, 0x412b, 0x0009]   # mov.w @(pool),r1 ; r1 += 0x2b0000 ; jmp @r1 ; nop
    code, th = stub(), thunk()
    assert STUB + len(code) <= THUNK and THUNK + len(th) <= THUNK + 0x40 and STUB >> 16 == 0x2b and (STUB & 0xffff) < 0x8000
    return [(STUB - BASE, code), (THUNK - BASE, th), (POOL_WORD - BASE, (STUB & 0xffff).to_bytes(2, 'big')),
            (ENTRY - BASE, b''.join(x.to_bytes(2, 'big') for x in hook))]


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
