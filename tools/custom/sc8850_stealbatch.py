#!/usr/bin/env python3
"""奪い取りの 1 段目を一括で回す (2026-10-21、発音の遅れのチューンナップ。実機は未試験)。

内蔵 ROM の 0x7258 の 1 段目 (0x7282-0x72d4) は、64 パート (0x450 バイトずつ、上から 0x1052850 の底まで) を順に回り、パートごとに
  フラグ (+0x0e の bit 5) が立っていなければ、必要な数 (0x10004d8) で表 0x200400 / 0x20040c / 0x200418 を選び、
  表 [+0x214] の関数 (notefix の内蔵 RAM の入口 e0 / e1 / e2) をモード 2 で呼ぶ → 必要な数が 0 なら 0 を返して抜ける →
  最後のパート (関数表の欄 0x1000598 = g47cc) を呼んで比べ、底でなければ次へ
奪い取りの場面ではほぼすべて空振り (押さえている音・今の音・ボイスのない音しかない) で、1 音あたり 64 回の関数の出入りと
フラッシュの表の読み出しが積もる (塊 32 音の区間の約 21 %、local/analysis/latency_tuning/README.md)。

0x7258 には手を付けない。表から呼ばれる内蔵 RAM の入口 (tools/custom/sc8850_servram.py の nf_fast) が、モード 2 で戻り先が 0x72bc
(1 段目の呼び出し) のときだけ、同じ内蔵 RAM の一括のループ (nf_fast の batch) へ進み、そのパートから底までを元と同じ順・同じ判定で回す:
  フラグ → 必要な数で表を選ぶ → 候補の有無を先回りと同じ判定で確かめ、あれば内蔵 RAM の入口を呼ぶ (notefix の確かめを通る)
  → 必要な数が 0 なら止める (0x7258 はそれを見て 0 を返す)
底まで回ったら FLAG に始めのパートを書いて戻る。0x7258 は続けて g47cc を呼ぶので、内蔵 RAM の g47cc は
「FLAG == r13 かつ 戻り先 0x72cc」のときだけ FLAG を消して r13 を返し、1 段目を終わらせる (ほかのタスクの呼び出しは素通り)。
一括のループをフラッシュに置いた試しは、1 パート 約 176 ステートで、かえって遅くなった (32 音 60.1 → 62.1 ms)。
内蔵 RAM に入れるため、塊の区間で使われていない g478e (0x20478e) と PRON の見回りの本体 (0x21fa20) をフラッシュに戻す。
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
STAGE1_RET, G47CC_RET = 0x72bc, 0x72cc     # 0x7258 の 1 段目の候補探しの呼び出し / 底の呼び出しの戻り先
STAGE2_END_RET = 0x7410                    # 0x7258 の 2 段目のパートの終わりの底の呼び出しの戻り先
PART_BOTTOM = 0x1052850                    # 底のパートの番地が入っている所 (元の g47cc 0x2047cc が返すもの)
NEEDED = 0x10004d8
TABLES = 0x200400                          # +0 / +12 / +24 (必要な数 1 / 2 / それ以外)
PART_SIZE = 0x450


def g47cc_src(flag):
    """内蔵 RAM の g47cc (元 0x2047cc: 底のパートの番地を返す)。r0-r3 を使う。
    戻り先 0x72cc (1 段目) で印 == r13 なら、印を消して r13 を返す (1 段目を終わらせる)。
    戻り先 0x7410 (2 段目のパートの終わり、2026-10-21 Build 0099) なら、次のパートから底まで、印 (+0x230 の bit 0) も音 (+0x258) もない
    パートを読み飛ばし、0x7258 の r13 を「仕事のあるパートの 1 つ手前」(なければ底) まで進めてから底を返す。元の 2 段目でも、
    そういうパートは 0x72f2 から何もせず 0x740a へ進むだけ。r13 を書き換えるのは、この呼ばれ方のときだけ"""
    return f"""
g47cc:  sts     pr,r1
        mov.w   #0x{STAGE2_END_RET:x},r0
        cmp/eq  r1,r0
        bt      s2
        mov.l   #0x{flag:x},r3
        mov.l   @r3,r0
        cmp/eq  r13,r0
        bf      n
        mov.w   #0x{G47CC_RET:x},r0
        cmp/eq  r1,r0
        bf      n
        mov     #0,r0
        mov.l   r0,@r3
        rts
        mov     r13,r0
n:      mov.l   #0x{PART_BOTTOM:x},r3
        rts
        mov.l   @r3,r0
s2:     mov.l   #0x{PART_BOTTOM:x},r3
        mov.l   @r3,r3              ; 底
        mov.w   #0x{PART_SIZE:x},r2
s2l:    cmp/eq  r13,r3
        bt      s2r                 ; 底まで来た: 0x7258 は底と比べて 2 段目を終える
        mov     r13,r1
        sub     r2,r1               ; 次のパート
        mov.w   #0x230,r0
        mov.b   @(r0,r1),r0
        tst     #1,r0
        bf      s2r                 ; 印つき: そこで仕事がある
        mov.w   #0x258,r0
        mov.l   @(r0,r1),r0
        tst     r0,r0
        bf      s2r                 ; 音がある
        bra     s2l
        mov     r1,r13              ; 空のパートは済んだことにする
s2r:    rts
        mov     r3,r0
"""


def g47cc(org, flag):
    code, _ = SA.assemble(org, g47cc_src(flag))
    return code
