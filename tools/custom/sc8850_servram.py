#!/usr/bin/env python3
"""SERV と PRON のタスクの熱い所を内蔵 RAM から走らせる (バグ候補 #15 とノート・オンの遅れ)。

重いボイスの見回り (SC8850_SERV_RATE.mid の 9 秒目、104 ボイス) は Build 0009 で 30.4 ms かかった (エミュ、1 命令ずつ):
大きな部分はプログラムのフラッシュから 1 命令約 5 ステートで走っていた (16 ビットのバス、待ち 1): 68 B の状態の
コピー (tools/custom/sc8850_fastcopy.py、21 %)、ボイスごとの処理 0x21f118 (6.8 %)、256 枠のループ 0x21f588 (3.8 %)。
同じ命令を SH7016 の内蔵 RAM から取り出せば 1 ステート。残るのは DRAM への読み書きだけ。
ノート・オン (MIDI の入力 -> XP のキー・オン) は PRON で約 1.3 ms 使い、そのうちタスクの本体 0x21fa20 (要求の枠を見回り、
RAM のポインターの表 0x10005xx を通して枠の数と枠の基点の読み出し 0x2048e2 / 0x2048c2 / 0x20476e を呼ぶ) が
フラッシュでの実行で 0.25 ms。

内蔵 RAM (3 KB) は埋まっている: RTOS の管理区画と、5 つの速いタスクのスタック。USB0、ASGN、SCRX のスタック
(0xfffff374-0xfffff88c、1304 B。測った深さ 124 / 268 / 164 B) を、DRAM の一度も使われない上端へ移す
(0x107f000-0x107f600、各 512 B: 起動時の消去 0x220c48 がどのタスクより先に 0x1050000-0x1080000 を 0 にし、その後は
0x1063a6c より上を誰も読み書きしない)。タスクの表 0x201008 (最初の SP) とスタックの番兵の表 0x220bd0
(起動時に 0x220b78 が置き、アイドルのタスク 0x220ba2 が確かめる) もそれに合わせる。空いた 1304 B に置くもの:
  COPY68 (XTRCT のコピー、1 ループ 4 ロング)、COPY248 (ROM の展開したコピーの入口。内蔵 ROM が読み込むロングと書き出す
  ロングだけ。触らないロングには番兵を入れて 1 巡に 1 回確かめ、旗のバイト 0x107f840 を '!' で出す)、枠の stub (ループの頭をやり直す)、
  枠のループ 0x21f588-0x21f65c とボイスの処理 0x21f118-0x21f270、PRON のタスクの本体 0x21fa20-0x21fa9c と 3 つの
  読み出し。どれも速くする当て物を当てた像から移す (定数が移すブロックの外にある PC 相対の読み込みには、ブロックの後ろに
  新しい定数プールを置く。分岐は中に留まる)。
像はフラッシュの空き 0x2b7100 に置く。読み込みの stub (0x2b7000) が、起動時にどのタスクより先に、スタックの番兵を置く処理の代わりに
走る (定数 0x2209bc。先に番兵を置く処理を呼び、それがスタックの場所を埋めてから写す)。見回りの処理 0x21f65c はフラッシュに残り、
定数 0x21f740 / 0x21f74c を通して RAM の写しを呼ぶ。PRON のタスクの表の項目と、ポインターの表の 3 つの読み出しの項目は
RAM を指す。

    local/venv/bin/python tools/custom/sc8850_servram.py > patch.txt      (xptrace の progpatch の行、速くする当て物の上に)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_fastcopy as FC  # noqa: E402
import sc8850_stealbatch as SB  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
RAM_LO, RAM_HI = 0xfffff374, 0xfffff88c          # もとの USB0 / ASGN / SCRX のスタック
NEW_STACKS = 0x107f000                           # DRAM: 番兵、USB0、番兵、ASGN、番兵、SCRX (各 0x200)
STACK_SIZE = 0x200
LOADER = 0x2b7000
IMAGE = 0x2b7100
BOOT_LITERAL, GUARD_INSTALL = 0x2209bc, 0x220b78    # 起動の手順が番兵を置く処理を呼ぶ所
TASK_TABLE = 0x201008                            # タスクごとに 20 B: 入口、最初の SP、TCB、待ち行列、引数
GUARD_TABLE = 0x220bd0                           # 番兵ごとに 8 B: 番地、4 文字の名前
TASKS = {'USB0': 0, 'ASGN': 1, 'SCRX': 3, 'PRON': 4, 'SERV': 9}
GUARDS = {'TOP1': 0, 'USB0': 2, 'ASGN': 3}       # 移したスタックの底の印だった番兵
SLOT_LOOP = (0x21f588, 0x21f65c, [(0x21f588, 0x21f5b0), (0x21f5b4, 0x21f640)])    # ブロック、コードの範囲
VOICE = (0x21f118, 0x21f270, [(0x21f118, 0x21f198), (0x21f1b8, 0x21f270)])
PRON_BODY = (0x21fa20, 0x21fa9c, [(0x21fa20, 0x21fa7e)])
GETTERS = [(0x2048e2, 0x2048e8), (0x2048c2, 0x2048c8), (0x20476e, 0x204774)]   # 枠の数、要求の基点、枠の基点
POINTER_TABLE = (0x2042c4, 0x204424)                                           # (関数, RAM の枠) の組
PASS_LITERALS = {0x21f740: 'slot', 0x21f74c: 'voice'}   # 0x21f65c の定数プールの中
PASS_CHECK_LITERAL, PASS_CHECK_TARGET = 0x21f744, 0x21f4ea   # 1 巡に 1 回: この呼び出しの後ろに番兵の確かめを付ける
SENTINEL = 0xc0dec0de
CANARY_FLAG = 0x107f840             # バイト: 作業域の写さないロングを誰かが変えたら立てる
CANARY_STUB = 0x2b7700
DRAW_LITERALS = [0x28cbc0, 0x28cee8]   # 演奏画面のメッセージ 1 / 3 の描画: 旗が立っている間は左上に '!'
DRAW_CHAR = 0x273c74

# 2026-10-21 (発音の遅れのチューンナップ): SERV の枠のループ (と stub、256 B) はフラッシュに戻し、空いた内蔵 RAM に
# ノート・オンの経路の 3 つを置く。枠のループは SERV の 1 巡の約 4 % (第 29 回)、塊の遅れには効いていなかった
# (改造を 1 本ずつ外した試験: 効いていたのは USB0 / ASGN / SCRX のスタックを DRAM へ移した側だけ)
NOTE_PATH = True
STEAL_BATCH = os.environ.get('SR_NO_BATCH') is None   # 奪い取りの 1 段目を一括で (2026-10-21、tools/custom/sc8850_stealbatch.py)
MAKE_ROOM = True          # 一括のために g478e と PRON の見回りの本体を内蔵 RAM から出す
P716C = os.environ.get('SR_NO_P716C') is None   # 2026-10-21 (Build 0095、ユーザー: とりあえず入れて実機で見る): SERV の voice を出し、PRON の 0x20716c を内蔵 RAM に (SERV の巡回 約 +12 %、和音 −2 %)
# PRON の見回りの 1 スロット 0x2070c4 と、そこから bsr で呼ぶ中心 0x20716c (定数の置き場も共有) をまとめて写す。
# SERV の voice を出すと、voice だけが使っていた内蔵 RAM の copy248 (212 B) も要らなくなる
if os.environ.get('SR_NO_P70C4') is None:   # 2026-10-21 Build 0104: 組み合わせの比べで、0x2070c4 も写すほうが SERV を変えずに速い (和音 −0.8 %)
    P716C_BLOCK = (0x2070c4, 0x2072f4, [(0x2070c4, 0x2071a2), (0x2071bc, 0x207222), (0x207234, 0x2072de)])
    P716C_ENTRIES = (0x2070c4, 0x20716c)
else:                     # (2026-10-21 Build 0099: 0x2070c4 は外す。168 B で和音 約 0.8 %、getter と 2 段目の読み飛ばしのほうが効く)
    P716C_BLOCK = (0x20716c, 0x2072f4, [(0x20716c, 0x2071a2), (0x2071bc, 0x207222), (0x207234, 0x2072de)])
    P716C_ENTRIES = (0x20716c,)
# 2026-10-21 (Build 0103、ユーザー: 内蔵 RAM の取り合いの続き): SERV の 68 B のコピー (copy68、148 B) をフラッシュの FC.COPY68 に戻し、
# PRON の部分音コピー 0x206da0 (定数の置き場まで 292 B、呼ぶのは 0x20716c の定数 0x20722c だけ) を内蔵 RAM に
DA0 = os.environ.get('SR_DA0') is not None   # (Build 0104 から既定は入れない: 和音 −0.5 % と引き換えに SERV の巡回 +5 %、P70C4 と同時には入らない)
DA0_BLOCK = (0x206da0, 0x206ec4, [(0x206da0, 0x206e92)])
DA0_CALLER_LITERAL = 0x20722c
PARTIAL248_FLASH = 0x2de600   # 2026-10-21: voice をフラッシュに戻したので、必要な語だけ写す部分コピー (fastcopy.copy248_partial) をフラッシュの空きに
                              # (中は内蔵 ROM のコピーの入口を区間ごとに呼ぶだけ。全部を写すより SERV の 1 割ほど軽い)
RINGPUT = (0x2040a0, 0x20411a, [(0x2040a0, 0x2040e8), (0x2040fe, 0x20411a)])   # SCRX の 8 B のリングへの書き込み (定数 0x25ab48 から)
RINGPUT_LITERAL = 0x25ab48
RINGPUT_RAM = False       # 2026-10-21: 0x2040a0 も内蔵 RAM に写せる (usbfast の書き込みを当ててから写す) が、156 B で見込み 0.4 %、ASGN のスタックの余裕が 56 B になるので入れない
RING8_RAM = os.environ.get('SR_NO_RING8') is None          # 2026-10-21: ASGN の受信リングの 8 B 読み出し 0x20411a も内蔵 RAM に (塊の区間で 0.9 ms、ASGN のスタックの余裕から)
G478E = (0x20478e, 0x2047b2, [(0x20478e, 0x2047b2)])   # スロット番号 -> スロットの番地 (0x7258 から関数表の欄 0x1000590 で)
G47CC = (0x2047cc, 0x2047d2, [(0x2047cc, 0x2047d2)])   # スロットの底 (0x7258 がスロットを進めるたびに関数表の欄 0x1000598 で)
RING8 = (0x20411a, 0x20416a, [(0x20411a, 0x20416a)])   # MIDI の受信リングから 8 B (ASGN の本体から定数 0x21f920 で)
RING8_LITERAL = 0x21f920
NF_TABLES = (0x200400, 0x20040c, 0x200418)              # notefix の表 (各 3 項目が同じ関数)
NF_FUNCS = (0x74aa, 0x756e, 0x7808)


def nf_fast(org, resel, flag=None):
    """notefix の速い道 (tools/custom/sc8850_notefix.py と同じ判定) を内蔵 RAM に。選び直しはフラッシュの resel へ。
    flag: 奪い取りの 1 段目を一括で回す (tools/custom/sc8850_stealbatch.py、2026-10-21)。モード 2 で戻り先が 0x7258 の
    1 段目 (0x72bc) のとき、そのパートから底までを batch が回し、底まで回ったら flag に始めのパートを書く"""
    import sh2asm as SA
    B = flag is not None
    to_batch = f"""        mov.w   #0x{SB.STAGE1_RET:x},r1  ; 0x7258 の 1 段目からなら、残りのパートを一括で
        cmp/eq  r1,r2
        bt      batch
""" if B else ''
    src = f"""
e0:     mov.l   #0x{NF_FUNCS[0]:x},r3
        bra     common
        nop
e1:     mov.l   #0x{NF_FUNCS[1]:x},r3
        bra     common
        nop
e2:     mov.l   #0x{NF_FUNCS[2]:x},r3
        bra     {'pre2' if B else 'check'}
        nop
common: mov     r5,r0               ; 0x74aa / 0x756e のモード 2 (0x7258 の 1 段目): 状態 1 の音・今の音・ボイスのない音は飛ばされる。
        exts.w  r0,r0               ; 飛ばされない音が 1 つもなければ、元の関数は何もせず 0 を返す → ここで先に返す
        cmp/eq  #2,r0               ; (0x7808 の入口 e2 は通らない: その中から e1 が呼ばれる)
        bf      check
        sts     pr,r2
{to_batch}        bsr     qscan
        nop
        lds     r2,pr
        bt      check               ; 候補がある: いつもの道
        rts
        mov     #0,r0
; ---- 候補の有無 (r4 = パート): 押さえている音 (状態 1)・今の音・ボイスのない音を飛ばし、残りがあれば T = 1。r0 / r6 / r7 を使う
qscan:  mov.w   #0x26c,r0
        mov.l   @(r0,r4),r7         ; 今の音
        add     #-20,r0
        mov.l   @(r0,r4),r6         ; いちばん古い音 (+0x258)、+20 で次へ
qs:     tst     r6,r6
        bt      qnone
        mov     #24,r0
        mov.b   @(r0,r6),r0
        extu.b  r0,r0
        cmp/eq  #1,r0
        bt      qskip
        cmp/eq  r7,r6
        bt      qskip
        mov.l   @(4,r6),r0
        tst     r0,r0
        bf      qyes
qskip:  mov.l   @(20,r6),r6
        bra     qs
        nop
qnone:  rts
        clrt
qyes:   rts
        sett
check:  mov.w   #0x26c,r0
        mov.l   @(r0,r4),r1
        tst     r1,r1
        bt      go
        mov.l   @(12,r1),r2
        cmp/eq  r4,r2
        bf      slow
        mov.l   @(4,r1),r2
        tst     r2,r2
        bt      slow
go:     jmp     @r3
        nop
slow:   mov.l   #0x{resel:x},r0
        jmp     @r0
        nop
"""
    if B:
        src += f"""
pre2:   mov     r5,r0
        exts.w  r0,r0
        cmp/eq  #2,r0
        bf      check
        sts     pr,r2
{to_batch}        bra     check
        nop
; ---- 一括 (0x7258 の 1 段目の残り): フラグ → 候補の有無 → あれば表の入口をモード 2 で → 必要な数が 0 なら止める
batch:  sts.l   pr,@-r15
        mov.l   r8,@-r15
        mov.l   r9,@-r15
        mov.l   r10,@-r15
        mov.l   r11,@-r15
        mov.l   r12,@-r15
        mov     r4,r8               ; 今のパート
        mov     r4,r12              ; 始めのパート
        mov.l   #0x{SB.PART_BOTTOM:x},r9
        mov.l   @r9,r9              ; 底
        mov.l   #0x{SB.NEEDED:x},r10
bloop:  mov     #14,r0
        mov.b   @(r0,r8),r0
        tst     #0x20,r0
        bf      bnext
        bsr     qscan
        mov     r8,r4
        bf      bnoc
        mov.w   @r10,r0             ; 必要な数で表を選ぶ (1 / 2 / それ以外)
        extu.w  r0,r0
        mov.l   #0x{SB.TABLES:x},r11
        cmp/eq  #1,r0
        bt      bsel
        add     #12,r11
        cmp/eq  #2,r0
        bt      bsel
        add     #12,r11
bsel:   mov.w   #0x214,r0
        mov.w   @(r0,r8),r0
        shll2   r0
        mov.l   @(r0,r11),r3        ; 内蔵 RAM の入口 (notefix の確かめを通る)
        mov     r8,r4
        jsr     @r3
        mov     #2,r5
bnoc:   mov.w   @r10,r0
        tst     r0,r0
        bt      bstop               ; 必要な数が 0: 0x7258 が見て 0 を返す
bnext:  cmp/eq  r8,r9
        bt      bdone
        mov.w   #0x{SB.PART_SIZE:x},r0
        bra     bloop
        sub     r0,r8
bdone:  mov.l   #0x{flag:x},r0
        mov.l   r12,@r0             ; g47cc が 1 度だけ r13 を返す
bstop:  mov.l   @r15+,r12
        mov.l   @r15+,r11
        mov.l   @r15+,r10
        mov.l   @r15+,r9
        mov.l   @r15+,r8
        lds.l   @r15+,pr
        rts
        mov     #0,r0
"""
    return SA.assemble(org, src)


def sext(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def relocate(img, block, new_base, overrides, base=BASE):
    """ブロック (始め, 終わり, コードの範囲) を new_base へ写す (4 で割った余りは同じ)。読む元がブロックの外にある PC 相対の
    読み込みは、ブロックの後ろの定数プールへ置き直す。ブロックの中の定数の値は overrides {元の番地: 値} で替える。
    バイト列 (ブロック + 新しい定数プール) を返す。"""
    start, end, code = block
    assert (start - new_base) % 4 == 0 and start % 2 == 0
    rd = lambda a, n: int.from_bytes(img[a - base:a - base + n], 'big')
    words = [rd(a, 2) for a in range(start, end, 2)]
    pool = []                                    # (大きさ, 値)
    fixes = []                                   # (語の位置, 大きさ, 定数プールの位置)
    delayed = False
    for lo, hi in code:
        for a in range(lo, hi, 2):
            w = words[(a - start) // 2]
            op = w >> 12
            src = None
            if op == 0x9:                        # mov.w @(disp,PC),Rn
                src, size = a + 4 + 2 * (w & 0xff), 2
            elif op == 0xd:                      # mov.l @(disp,PC),Rn
                src, size = ((a + 4) & ~3) + 4 * (w & 0xff), 4
            elif w & 0xff00 == 0xc700:           # mova
                raise AssertionError(f'{a:x} に mova がある')
            elif op in (0xa, 0xb):               # bra / bsr
                t = a + 4 + 2 * sext(w & 0xfff, 12)
                assert start <= t < end, f'{a:x} の分岐がブロックの外へ出る -> {t:x}'
            elif w & 0xf900 == 0x8900:           # bt / bf / bt/s / bf/s
                t = a + 4 + 2 * sext(w & 0xff, 8)
                assert start <= t < end, f'{a:x} の分岐がブロックの外へ出る -> {t:x}'
            if src is not None:
                assert not delayed, f'PC-relative load in a delay slot at {a:x}'
                if start <= src < end:
                    pass                         # ブロックと一緒に動く
                else:
                    v = overrides.get(src, rd(src, size))
                    if (size, v) not in pool:
                        pool.append((size, v))
                    fixes.append(((a - start) // 2, size, pool.index((size, v))))
            # jsr / jmp / bsrf / braf, rts / rte, bra / bsr, bt/s / bf/s
            delayed = (w & 0xf0ff) in (0x400b, 0x402b, 0x0003, 0x0023) or w in (0x000b, 0x002b) or op in (0xa, 0xb) \
                or w & 0xfd00 == 0x8d00
    for a, v in overrides.items():
        if start <= a < end:                     # ブロックの中のロングの定数
            assert a % 4 == 0 and all(a + 4 <= lo or a >= hi for lo, hi in code), hex(a)
            words[(a - start) // 2], words[(a - start) // 2 + 1] = v >> 16, v & 0xffff
    # 新しい定数プール: 先にロング (4 の倍数に揃える)、次に語
    out = list(words)
    if (new_base + 2 * len(out)) % 4:
        out.append(0x0009)
    slots = {}
    for i, (size, v) in enumerate(pool):
        if size == 4:
            slots[i] = len(out)
            out += [v >> 16, v & 0xffff]
    for i, (size, v) in enumerate(pool):
        if size == 2:
            slots[i] = len(out)
            out.append(v & 0xffff)
    for wi, size, pi in fixes:
        a = new_base + 2 * wi
        s = new_base + 2 * slots[pi]
        if size == 4:
            disp = (s - ((a + 4) & ~3)) // 4
            assert 0 <= disp < 256 and (s - ((a + 4) & ~3)) % 4 == 0, (hex(a), hex(s))
        else:
            disp = (s - (a + 4)) // 2
            assert 0 <= disp < 256, (hex(a), hex(s))
        out[wi] = (out[wi] & 0xff00) | disp
    return b''.join(x.to_bytes(2, 'big') for x in out)


def copy68_loop():
    """tools/sc8850_fastcopy.copy68_xtrct の、真ん中の 16 ロングを 4 回のループにしたもの (RAM では 1 命令 1 ステートなので、
    ループの分はコピーの約 6 %)。約束は同じ: r1 = 写し先、r2 = 写し元、どちらか一方が 4 で割って 2 余る。r0、r1 は
    壊し、r2-r6 は保つ。"""
    a = Asm(0)
    a.w += [0x2f26, 0x2f36, 0x2f46, 0x2f56, 0x2f66]       # push r2-r6
    a.w += [0x6013, 0xc802]                                # mov r1,r0 ; tst #2,r0
    a.br(0x89, 'B')                                        # bt caseB (写し先が 4 の倍数)
    # 場合 A: 写し先 = 4 で割って 2 余る、写し元は 4 の倍数: 写し先へ hi(S0)、次に k = 0..15 で lo(Sk) << 16 | hi(Sk+1)、最後に lo(S16)
    a.w += [0x6326, 0x6033, 0x4029, 0x2101, 0x7102]        # mov.l @r2+,r3 ; r0 = S0 >> 16 ; mov.w r0,@r1 ; add #2,r1
    a.w += [0xe604]                                        # mov #4,r6
    a.label('la')
    for cur, nxt in ((3, 4), (4, 3), (3, 4), (4, 3)):
        a.w += [0x6026 | (nxt << 8), 0x6503 | (nxt << 4), 0x250d | (cur << 4), 0x2152, 0x7104]   # 次を読む ; xtrct ; 書く ; r1 += 4
    a.w += [0x4610]                                        # dt r6
    a.br(0x8b, 'la')
    a.w += [0x2131]                                        # mov.w r3,@r1     lo(S16) (r3 holds S16 after 16 loads)
    a.br(0xa0, 'X')
    a.w += [0x0009]
    a.label('B')                                           # 写し先は 4 の倍数、写し元 = 4 で割って 2 余る: 写し先 k = lo(Lk) << 16 | hi(Lk+1)、Lk は 写し元 - 2 から
    a.w += [0x72fe, 0x6326, 0xe604]                        # add #-2,r2 ; mov.l @r2+,r3 (L0) ; mov #4,r6
    a.label('lb')
    for cur, nxt in ((3, 4), (4, 3), (3, 4), (4, 3)):
        a.w += [0x6026 | (nxt << 8), 0x6503 | (nxt << 4), 0x250d | (cur << 4), 0x2152, 0x7104]
    a.w += [0x4610]
    a.br(0x8b, 'lb')
    a.w += [0x6426, 0x6543, 0x253d, 0x2152]                # L17: mov.l @r2+,r4 ; mov r4,r5 ; xtrct r3,r5 ; mov.l r5,@r1
    a.label('X')
    a.w += [0x66f6, 0x65f6, 0x64f6, 0x63f6, 0x000b, 0x62f6]   # pop r6-r3 ; rts ; pop r2
    return a.finish()


def slot_stub(org, to_b6, to_60e):
    """枠のループの元の頭 (割り込みを止め、状態のバイトを読み直す)、その後にループの RAM の写しへ進む:
    状態 0 なら 0x21f60e の写し、それ以外は 0x21f5b6 の写し (r0 = 状態)。"""
    a = Asm(org)
    a.lit(3, 0xffffff0f)
    a.w += [0x0002, 0x2039, 0xcb70, 0x400e]       # stc sr,r0 ; and r3,r0 ; or #0x70,r0 ; ldc r0,sr
    a.w += [0x84e2, 0x600c, 0x8800]               # mov.b @(2,r14),r0 ; extu.b r0,r0 ; cmp/eq #0,r0
    a.br(0x8b, 'b6')
    a.lit(3, to_60e)
    a.w += [0x432b, 0x0009]                       # jmp @r3 ; nop
    a.label('b6')
    a.lit(3, to_b6)
    a.w += [0x432b, 0x0009]
    return a.finish()


def ram_image(img):
    """(RAM_LO に置くバイト列, {名前: RAM の番地})。"""
    parts, at = [], RAM_LO

    def add(name, data, align_like=0):
        nonlocal at
        at += (align_like - at) % 4                # 番地を 4 で割った余りを元のブロックと同じに
        parts.append((name, at, data))
        where[name] = at
        at += len(data) + (-len(data) % 4)

    where = {}
    if not DA0:
        add('copy68', copy68_loop())
    at += (-at) % 4
    if not P716C:                                 # (voice だけが使う)
        add('copy248', FC.copy248_partial(at))
    if NOTE_PATH:
        import sc8850_notefix as NF
        _, nfl = NF.stub()
        at += (-at) % 4
        if STEAL_BATCH:                            # 一括の印 (起動時に 0 で写される)
            at += (-at) % 4
            add('sb_flag', bytes(4))
        code, labels = nf_fast(at, nfl['resel'], where['sb_flag'] if STEAL_BATCH else None)
        add('nfast', code)
        where.update({f'nf_{k}': v for k, v in labels.items() if k in ('e0', 'e1', 'e2')})
        if not MAKE_ROOM:                          # (一括のときは場所を譲る: 塊の区間で 0.00 ms)
            add('g478e', relocate(img, G478E, at + (G478E[0] - at) % 4, {}), G478E[0])
        # (0x20411a は 2026-10-21 にいったん入れたが効きが小さく、先回りの判定に場所を譲った)
        if STEAL_BATCH:                            # 印を 1 度だけ使う g47cc
            at += (-at) % 4
            add('g47cc', SB.g47cc(at, where['sb_flag']))
        else:
            add('g47cc', relocate(img, G47CC, at + (G47CC[0] - at) % 4, {}), G47CC[0])
    else:
        slot_at = (at + 3 * 0x20 + 3) & ~3             # 枠の stub が先。その大きさは組み立てた後に分かる
        stub = slot_stub(at, 0, 0)
        slot_at = at + ((len(stub) + 3) & ~3)
        stub = slot_stub(at, slot_at + (0x21f5b6 - 0x21f588), slot_at + (0x21f60e - 0x21f588))
        add('stub', stub)
        assert where['stub'] + ((len(stub) + 3) & ~3) == slot_at
        add('slot', relocate(img, SLOT_LOOP, slot_at, {0x21f5b0: where['stub'], 0x21f650: where['copy68']}))
    at += (-at) % 4                               # ボイスの処理と PRON の本体は 4 バイトの境から始める
    if P716C:
        add('p716c', relocate(img, P716C_BLOCK, at + (P716C_BLOCK[0] - at) % 4, {}), P716C_BLOCK[0])
    else:
        add('voice', relocate(img, VOICE, at, {0x21f2b0: where['copy248']}))
    if DA0:
        at += (DA0_BLOCK[0] - at) % 4
        add('da0', relocate(img, DA0_BLOCK, at, {}), DA0_BLOCK[0])
    if not MAKE_ROOM:                              # (一括のときは場所を譲る: PRON の見回りは塊の区間で 0.05 ms)
        add('pron', relocate(img, PRON_BODY, at, {}))
    for lo, hi in GETTERS:
        at += (lo - at) % 4
        add(f'get{lo:x}', relocate(img, (lo, hi, [(lo, hi)]), at, {}), lo)
    if RING8_RAM:
        at += (RING8[0] - at) % 4
        add('ring8', relocate(img, RING8, at, {}), RING8[0])
    if RINGPUT_RAM:
        import sc8850_usbfast as UFA
        tmp = bytearray(img)
        for o, d in UFA.image_patches(bytes(img)):
            a0 = o + BASE
            if a0 < RINGPUT[1] and a0 + len(d) > RINGPUT[0]:
                tmp[o:o + len(d)] = d
        at += (RINGPUT[0] - at) % 4
        add('rput', relocate(bytes(tmp), RINGPUT, at, {}), RINGPUT[0])
    assert at <= RAM_HI, f'RAM の像が大きすぎる: {at:x} で終わる'
    out = bytearray()
    for name, a, data in parts:
        out += b'\0' * (a - RAM_LO - len(out))
        out += data
    out += b'\0' * (-len(out) % 4)
    return bytes(out), where


def loader(n_longs):
    """起動の手順が番兵を置く処理を呼ぶ所の代わり: 先に番兵を置く処理を走らせ (内蔵のスタックの場所全体を 0x20202020 で
    埋めるので、後だと像が消える)、それから像を写し、起動の手順へ戻る。"""
    a = Asm(LOADER)
    a.w += [0x4f22]                               # sts.l pr,@-r15
    a.lit(0, GUARD_INSTALL)
    a.w += [0x400b, 0x0009]                       # jsr @r0 ; nop
    a.lit(1, IMAGE)
    a.lit(2, RAM_LO)
    a.lit(3, n_longs)
    a.label('loop')
    a.w += [0x6016, 0x2202, 0x7204, 0x4310]       # mov.l @r1+,r0 ; mov.l r0,@r2 ; add #4,r2 ; dt r3
    a.br(0x8b, 'loop')
    a.lit(0, SENTINEL)                            # コピーがもう触らない作業域のロングに番兵を入れる
    for k in FC.COPY248_UNTOUCHED:
        a.lit(1, FC.WORK248 + 4 * k)
        a.w += [0x2102]                           # mov.l r0,@r1
    a.w += [0x4f26, 0x000b, 0x0009]               # lds.l @r15+,pr ; rts ; nop
    return a.finish()


def canary_stub(org):
    """0x21f4ea (1 巡に 1 回) の後: 番兵の値でない所が 1 つでもあれば -> 旗のバイト = 1。"""
    a = Asm(org)
    a.w += [0x4f22]
    a.lit(1, PASS_CHECK_TARGET)
    a.w += [0x410b, 0x0009]
    a.lit(2, SENTINEL)
    a.lit(3, 0xdeadbeef)                          # 番地の表 (コードの後ろ)
    a.w += [0xe400 | len(FC.COPY248_UNTOUCHED)]
    a.label('loop')
    a.w += [0x6136, 0x6012, 0x3020]               # mov.l @r3+,r1 ; mov.l @r1,r0 ; cmp/eq r2,r0
    a.br(0x8b, 'bad')
    a.w += [0x4410]                               # dt r4
    a.br(0x8b, 'loop')
    a.br(0xa0, 'done')
    a.w += [0x0009]
    a.label('bad')
    a.lit(1, CANARY_FLAG)
    a.w += [0xe001, 0x2100]                       # mov #1,r0 ; mov.b r0,@r1
    a.label('done')
    a.w += [0x4f26, 0x000b, 0x0009]
    code = bytearray(a.finish())
    pos = code.find((0xdeadbeef).to_bytes(4, 'big'))
    assert pos >= 0
    code[pos:pos + 4] = (org + len(code)).to_bytes(4, 'big')
    return bytes(code) + b''.join((FC.WORK248 + 4 * k).to_bytes(4, 'big') for k in FC.COPY248_UNTOUCHED)


def flag_draw_stub(org, target):
    """演奏画面の描画の後: 番兵の旗が立っている間、3 桁目・点の 11 行目に '!'。"""
    a = Asm(org)
    a.w += [0x4f22]
    a.lit(1, target)
    a.w += [0x410b, 0x0009]
    a.lit(1, CANARY_FLAG)
    a.w += [0x6010, 0x2008]                       # mov.b @r1,r0 ; tst r0,r0
    a.br(0x89, 'done')
    a.w += [0xe403, 0xe50b, 0xe621]               # column 3, row 11, '!'
    a.lit(1, DRAW_CHAR)
    a.w += [0x410b, 0x0009]
    a.label('done')
    a.w += [0x4f26, 0x000b, 0x0009]
    return a.finish()


def late_patches(img):
    """ほかの改造をすべて当てた後に当てる (描画の定数はもうモードの表示の stub を指している): '!' の重ね描き。"""
    rd = lambda a, n: int.from_bytes(img[a - BASE:a - BASE + n], 'big')
    out, at = [], CANARY_STUB + 0x80          # 0x2b7780-0x2b77ff (tools/custom/sc8850_playmeter.py は 0x2b7800 から)
    for lit in DRAW_LITERALS:
        code = flag_draw_stub(at, rd(lit, 4))
        out += [(at - BASE, code), (lit - BASE, at.to_bytes(4, 'big'))]
        at += len(code) + (-len(code) % 16)
    assert at <= 0x2b7800
    blocks = [(n, blk) for n, blk, on in (('p716c', P716C_BLOCK, P716C), ('da0', DA0_BLOCK, DA0)) if on]
    if blocks:
        # 内蔵 RAM の 0x2070c4-0x2072f4 の写しは改造を当てる前の像から作るので、ほかの改造が書き換えた定数の置き場
        # (0x2071b8 = pronfast の 0x2d1000 など) を最後の像の値で上書きする (2026-10-21: これがないと元の遅いコピーを呼んだ)
        data, where = ram_image(img)             # 像の大きさ (中身は img の今の値: 内蔵 RAM の像の書き込みは済んでいる)
        data = bytearray(img[IMAGE - BASE:IMAGE - BASE + len(data)])
        for name, (lo, hi, code) in blocks:
            pools, a = [], lo
            for c0, c1 in code:
                if a < c0:
                    pools.append((a, c0))
                a = c1
            if a < hi:
                pools.append((a, hi))
            for p0, p1 in pools:
                off = where[name] - RAM_LO + (p0 - lo)
                data[off:off + (p1 - p0)] = img[p0 - BASE:p1 - BASE]
        out.append((IMAGE - BASE, bytes(data)))  # tools/custom/sc8850_mods.py が前の像の書き込みと差し替える
    return out


def image_patches(img):
    """tools/custom/sc8850_speedup.py をもう載せた像に当てる [(プログラム ROM の位置, バイト列)] (枠の頭とコピーの定数は
    その像から移す)。"""
    rd = lambda a, n: int.from_bytes(img[a - BASE:a - BASE + n], 'big')
    assert rd(0x21f5b0, 4) == FC.SLOT_STUB and rd(0x21f650, 4) == FC.COPY68 and rd(0x21f2b0, 4) == FC.COPY248R, '速くする当て物が入っていない'
    assert rd(0x21f740, 4) == 0x21f588 and rd(0x21f74c, 4) == 0x21f118
    assert rd(BOOT_LITERAL, 4) == GUARD_INSTALL and rd(TASK_TABLE + 20 * TASKS['PRON'], 4) == PRON_BODY[0]
    data, where = ram_image(img)
    assert len(data) % 4 == 0
    out = [(IMAGE - BASE, data), (LOADER - BASE, loader(len(data) // 4))]
    assert LOADER + len(out[1][1]) <= IMAGE
    out.append((BOOT_LITERAL - BASE, LOADER.to_bytes(4, 'big')))
    if 'pron' in where:
        out.append((TASK_TABLE + 20 * TASKS['PRON'] - BASE, where['pron'].to_bytes(4, 'big')))
    for lo, hi in GETTERS:
        slots = [a for a in range(POINTER_TABLE[0], POINTER_TABLE[1], 8) if rd(a, 4) == lo]
        assert len(slots) == 1, hex(lo)
        if f'get{lo:x}' in where:
            out.append((slots[0] - BASE, where[f'get{lo:x}'].to_bytes(4, 'big')))
    for k, name in enumerate(('USB0', 'ASGN', 'SCRX')):
        sp = NEW_STACKS + STACK_SIZE * (k + 1)
        slot = TASK_TABLE + 20 * TASKS[name] + 4
        assert rd(slot, 4) in (0xfffff524, 0xfffff6d8, 0xfffff88c)
        out.append((slot - BASE, sp.to_bytes(4, 'big')))
    for k, name in enumerate(('TOP1', 'USB0', 'ASGN')):
        slot = GUARD_TABLE + 8 * GUARDS[name]
        assert img[slot + 4 - BASE:slot + 8 - BASE] == name.encode()
        out.append((slot - BASE, (NEW_STACKS + STACK_SIZE * k).to_bytes(4, 'big')))
    for lit, name in PASS_LITERALS.items():
        if NOTE_PATH and name == 'slot':
            continue                             # 枠のループはフラッシュのまま (0x21f588)
        if name not in where:
            continue
        out.append((lit - BASE, where[name].to_bytes(4, 'big')))
    if P716C:                                    # voice (フラッシュ) の 248 B のコピーを部分コピーへ
        code = FC.copy248_partial(PARTIAL248_FLASH)
        assert PARTIAL248_FLASH + len(code) <= 0x2de800 and all(x == 0xff for x in img[PARTIAL248_FLASH - BASE:PARTIAL248_FLASH - BASE + len(code)])
        out += [(PARTIAL248_FLASH - BASE, code), (0x21f2b0 - BASE, PARTIAL248_FLASH.to_bytes(4, 'big'))]
    if 'rput' in where:
        assert rd(RINGPUT_LITERAL, 4) == RINGPUT[0]
        out.append((RINGPUT_LITERAL - BASE, where['rput'].to_bytes(4, 'big')))
    if 'ring8' in where:
        assert rd(RING8_LITERAL, 4) == RING8[0]
        out.append((RING8_LITERAL - BASE, where['ring8'].to_bytes(4, 'big')))
    if 'da0' in where:                           # 0x20716c から呼ぶ定数を内蔵 RAM の写しへ (late_patches が写しの定数の置き場にも入れる)、
        assert rd(DA0_CALLER_LITERAL, 4) == DA0_BLOCK[0] and DA0_BLOCK[0] % 4 == 0   # フラッシュの頭も写しへ跳ぶ
        out.append((DA0_CALLER_LITERAL - BASE, where['da0'].to_bytes(4, 'big')))
        out.append((DA0_BLOCK[0] - BASE, bytes.fromhex('d001402b00090009') + where['da0'].to_bytes(4, 'big')))
    if 'p716c' in where:                         # フラッシュの頭を内蔵 RAM の写しへ: mov.l @(lit),r0 ; jmp @r0 ; nop ; nop ; .long
        for e in P716C_ENTRIES:                  # (どちらも 4 の倍数の番地: 定数は +8)
            assert e % 4 == 0
            out.append((e - BASE, bytes.fromhex('d001402b00090009') + (where['p716c'] + e - P716C_BLOCK[0]).to_bytes(4, 'big')))
    if NOTE_PATH:
        if 'copy68' in where:
            out.append((0x21f650 - BASE, where['copy68'].to_bytes(4, 'big')))   # フラッシュの枠のループのコピーは内蔵 RAM の速いコピーへ
        slots = [a for a in range(POINTER_TABLE[0], POINTER_TABLE[1], 8) if rd(a, 4) == G478E[0]]
        assert len(slots) == 1
        if 'g478e' in where:
            out.append((slots[0] - BASE, where['g478e'].to_bytes(4, 'big')))
        slots = [a for a in range(POINTER_TABLE[0], POINTER_TABLE[1], 8) if rd(a, 4) == G47CC[0]]
        assert len(slots) == 1
        out.append((slots[0] - BASE, where['g47cc'].to_bytes(4, 'big')))
    assert rd(PASS_CHECK_LITERAL, 4) == PASS_CHECK_TARGET
    if not os.environ.get('MODS_NO_DEV'):         # (MODS_NO_DEV=1: 番兵の確かめを抜いて比べる)
        code = canary_stub(CANARY_STUB)
        assert len(code) <= 0x80
        out += [(CANARY_STUB - BASE, code), (PASS_CHECK_LITERAL - BASE, CANARY_STUB.to_bytes(4, 'big'))]

    return out


def nf_table_patches(img):
    """notefix の 3 つの表を内蔵 RAM の入口へ (NOTE_PATH のとき。tools/custom/sc8850_mods.py が notefix の表の分を置き換える)"""
    if not NOTE_PATH:
        return []
    _, where = ram_image(img)
    return [(t - BASE, where[f'nf_e{k}'].to_bytes(4, 'big') * 3) for k, t in enumerate(NF_TABLES)]


def script_lines(img):
    out = []
    for off, data in image_patches(img):
        for k in range(0, len(data), 64):
            out.append(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
    return out


if __name__ == '__main__':
    import sc8850_fastparam as FP
    import sc8850_speedup as SU
    img = SU.apply(FP.rom())
    data, where = ram_image(img)
    print('\n'.join(script_lines(bytes(img))))
    print(f'# RAM の像 {RAM_HI - RAM_LO} B のうち {len(data)} B。' + ', '.join(f'{k} {v:x}' for k, v in where.items()), file=sys.stderr)
