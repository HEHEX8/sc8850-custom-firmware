#!/usr/bin/env python3
"""EFX の切り替えを速くする試し (2026-10-20、sc8850_efxwait.py の続き。エミュで攻めて、効く組み合わせを選ぶ)。

切り替えの段階 (0x270144 が RAM 0x1053c48 の段階を 20 ms の刻みで進める、第 91 回):
  1 出力を絞る (0x270aa2 / 0x270ac4: LSP 0x86 / 0x1f6 / 0x81 / 0x1f1 を 1 ずつ 0 へ) → 刻み 2 → 3 ERAM 消去のプログラム → 刻み 4 →
  5 EFX のプログラムとパラメーター → 刻み 3 → 6 種類ごとの関数 (Reverb は 0x26b648) と出力を 1 ずつ 127 へ
厚い曲 (jks_main.mid) では、Build 0081 でも種類の SysEx から出力が戻るまで約 0.83 s。

部品 (どれも「段階が 1〜6 のとき」だけ働く。段階 0 / 7 のパラメーター変更は純正のまま):
  skipwait  空ループの待ち 0x2705b0 (sc8850_efxwait.py の WAIT) をすぐ戻す
  direct    1 ずつの上げ下げ 0x270d84 (下位バイト) / 0x270df8 (上位バイト) を、最後の書き込み 0x270bce / 0x270c0c へ直行させる。
            fade = k なら出力の 4 語 (0x81 / 0x86 / 0x1f1 / 0x1f6) だけは k ずつのフェードを残す (0 なら一気)
  ticks     段階 1 / 3 / 5 が設定する刻みの数 (純正 2 / 4 / 3)

    local/venv/bin/python tools/custom/sc8850_efxswitch.py IN.bin OUT.bin [--skipwait] [--direct [--fade K]] [--ticks A,B,C]
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_resetfast as RS  # noqa: E402
import sc8850_efxwait as EW  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2de500, 0x2de700             # 空きフラッシュ (efxwait の後ろ)
STATE = 0x1053c48                           # 切り替えの段階 (32 ビット)
LO_RAMP, LO_SET = 0x270d84, 0x270bce        # 下位バイトの上げ下げ (r4 = 番地、r5 = 目標) と、その最後の書き込み
HI_RAMP, HI_SET = 0x270df8, 0x270c0c        # 上位バイトの上げ下げと、その最後の書き込み
LO_HEAD = [0x2fe6, 0x2fd6, 0x2fc6, 0x6c43, 0x2fb6, 0x4f22]   # 0x270d84-0x270d8f (飛び先で上書きする 6 語)
HI_HEAD = [0x2fe6, 0x2fd6, 0x2fc6, 0x6d43, 0x2fb6, 0x2fa6]   # 0x270df8-0x270e03
OUT_WORDS = (0x81, 0x86, 0x1f1, 0x1f6)
TICK_SITES = {1: (0x27019a, 0xe302), 3: (0x2701ce, 0xe104), 5: (0x270202, 0xe103)}   # mov #n,rX


def in_switch(a, label):
    """段階が 1〜6 なら label へ (r0 / r1 を使う)"""
    a.lit(0, STATE)
    a.w += [0x6002, 0x70ff, 0xe105, 0x3016]  # mov.l @r0,r0 ; add #-1,r0 ; mov #5,r1 ; cmp/hi r1,r0 (段階 - 1 > 5 なら T)
    a.br(0x8b, label)                       # bf: 切り替え中


def jump(a, target):
    a.lit(0, target)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop


def hook(org):
    """関数の頭 12 B: mov.l @(+8),r0 ; jmp @r0 ; nop ; nop ; .long org"""
    return bytes.fromhex('d001402b00090009') + org.to_bytes(4, 'big')


def lo_stub(org, fade):
    """0x270d84 の代わり。切り替え中: 出力の 4 語は fade ずつ (fade = 0 なら一気)、ほかは一気に 0x270bce へ"""
    a = RS.Asm(org)
    in_switch(a, 'sw')
    a.label('orig')
    a.w += LO_HEAD
    jump(a, LO_RAMP + 12)
    a.label('sw')
    if fade:
        # r4 が出力の語なら fade の歩幅の上げ下げ (下の FADE) へ
        for k, w in enumerate(OUT_WORDS):
            a.lit(1, w)
            a.w += [0x3410]                 # cmp/eq r1,r4
            a.br(0x89, 'fade')
    jump(a, LO_SET)
    if fade:
        a.label('fade')                     # 今の値 (0x27130c と同じ: 控えの表 0x1053cc0 の下位バイト) から r5 へ fade ずつ
        a.w += [0x2fe6, 0x2fd6, 0x2fc6, 0x4f22]          # r14, r13, r12, pr を積む
        a.w += [0x6c43, 0x6d5c]                          # mov r4,r12 (番地) ; extu.b r5,r13 (目標)
        a.lit(0, 0x1053cc0)
        a.w += [0x614d, 0x7180, 0x4108, 0x011e, 0x6e1c]  # extu.w r4,r1 ; add #-128,r1 ; shll2 r1 ; mov.l @(r0,r1),r1 ; extu.b r1,r14 (今)
        a.label('floop')
        a.w += [0x3ed0]                                  # cmp/eq r13,r14
        a.br(0x89, 'fend')
        a.w += [0x3ed3]                                  # cmp/ge r13,r14 (今 >= 目標)
        a.br(0x89, 'fdown')
        a.w += [0x7e00 | fade, 0x3ed7]                   # add #fade,r14 ; cmp/gt r13,r14 (行き過ぎ)
        a.br(0x8b, 'fput')
        a.br(0xa, 'fput')
        a.w += [0x6ed3]                                  # mov r13,r14
        a.label('fdown')
        a.w += [0x7e00 | (-fade & 0xff), 0x3ed3]         # add #-fade,r14 ; cmp/ge r13,r14
        a.br(0x89, 'fput')
        a.w += [0x6ed3]                                  # mov r13,r14
        a.label('fput')
        a.lit(1, 0x270e72)                               # 純正の 1 歩の書き込み (r4 = 番地、r5 = 値)
        a.w += [0x64c3, 0x410b, 0x65e3]                  # mov r12,r4 ; jsr @r1 ; mov r14,r5
        a.br(0xa, 'floop')
        a.w += [0x0009]
        a.label('fend')
        a.w += [0x64c3, 0x65d3, 0x4f26, 0x6cf6, 0x6df6, 0x6ef6]   # r4, r5 を戻し、pr, r12, r13, r14 を戻す
        jump(a, LO_SET)
    return a.finish()


def hi_stub(org):
    a = RS.Asm(org)
    in_switch(a, 'sw')
    a.w += HI_HEAD
    jump(a, HI_RAMP + 12)
    a.label('sw')
    jump(a, HI_SET)
    return a.finish()


def wait_stub():
    """sc8850_efxwait.WAIT の頭に「切り替え中ならすぐ戻る」を足した版 (同じ番地 EW.ORG に置き換える)"""
    a = RS.Asm(EW.ORG)
    in_switch(a, 'ret')
    a.w += [0x2f26, 0x2f36]
    a.lit(3, EW.TICK)
    a.w += [0x6232, 0x6143, 0x4119, 0x6013, 0x4009, 0x310c, 0x4009, 0x310c, 0x7102, 0x2448]
    a.br(0x89, 'done')
    a.label('outer')
    a.w += [0xe000 | EW.INNER]
    a.label('inner')
    a.w += [0x4010]
    a.br(0x8b, 'inner')
    a.w += [0x6032, 0x3028, 0x3012]
    a.br(0x89, 'done')
    a.w += [0x4410]
    a.br(0x8b, 'outer')
    a.label('done')
    a.w += [0x63f6, 0x000b, 0x62f6]
    a.label('ret')
    a.w += [0x000b, 0x0009]
    code = a.finish()
    assert EW.ORG + len(code) <= EW.LIMIT
    return code


def image_patches(img, skipwait=False, direct=False, fade=0, ticks=None):
    out = []
    if skipwait:
        out.append((EW.ORG - BASE, wait_stub()))
    org = ORG
    if direct:
        lo = lo_stub(org, fade)
        out += [(org - BASE, lo), (LO_RAMP - BASE, hook(org))]
        org = (org + len(lo) + 15) & ~15
        hi = hi_stub(org)
        out += [(org - BASE, hi), (HI_RAMP - BASE, hook(org))]
        org += len(hi)
        assert bytes(img[LO_RAMP - BASE:LO_RAMP - BASE + 12]) == b''.join(w.to_bytes(2, 'big') for w in LO_HEAD)
        assert bytes(img[HI_RAMP - BASE:HI_RAMP - BASE + 12]) == b''.join(w.to_bytes(2, 'big') for w in HI_HEAD)
    assert org <= LIMIT
    if ticks:
        for st, n in zip((1, 3, 5), ticks):
            at, w = TICK_SITES[st]
            assert int.from_bytes(img[at - BASE:at - BASE + 2], 'big') == w
            out.append((at - BASE, ((w & 0xff00) | n).to_bytes(2, 'big')))
    return out


FADE, TICKS = 4, (1, 4, 1)                  # 選んだ組み合わせ (2026-10-20、エミュの jks_main.mid と全種の試験、Build 0082)


def build_patches(img):
    """ビルドに入れる形: efxwait の飛び先 + 切り替え中は戻る WAIT + 一気の上げ下げ (出力は FADE ずつ) + 刻み TICKS"""
    assert bytes(img[EW.DELAY - BASE:EW.DELAY - BASE + len(EW.DELAY_ORIG)]) == EW.DELAY_ORIG, 'the delay loop differs'
    return [(EW.DELAY - BASE, EW.hook())] + image_patches(img, True, True, FADE, TICKS)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('inp')
    ap.add_argument('out')
    ap.add_argument('--skipwait', action='store_true')
    ap.add_argument('--direct', action='store_true')
    ap.add_argument('--fade', type=int, default=0)
    ap.add_argument('--ticks')
    a = ap.parse_args()
    img = bytearray(open(a.inp, 'rb').read())
    t = [int(x) for x in a.ticks.split(',')] if a.ticks else None
    for o, d in image_patches(img, a.skipwait, a.direct, a.fade, t):
        img[o:o + len(d)] = d
    open(a.out, 'wb').write(img)
