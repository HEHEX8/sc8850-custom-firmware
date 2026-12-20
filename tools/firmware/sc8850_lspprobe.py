#!/usr/bin/env python3
"""実機のインサーションエフェクトの DSP (LSP、MB87837) を命令ごとに測る (第 85 回)。試験のプログラムを
改造ファームの LSPWRITE (30 0D、純正の書きの手順) で LSP へ入れて走らせ、リングを LSPDUMP (30 0C) と peek で
読み戻す。同じメッセージをエミュでも走らせる (リングは xptrace の 'lspring' で読む)。試験はどれも、
即値から入力 X を作って作業の升に蓄え、試す命令を走らせ、A (または B) を結果の升に蓄える。結果の升は
リングのずれ 0x20 から 4 つおきなので、ずれ 0x21-0x23 + 4k が周の間ずっと結果 k を持ち、
実機の 1 標本に 1 回読む吸い出し (ずれ 2 つおき) でもどれかが見える。結果 0 と最後は目印。

    local/venv/bin/python tools/firmware/sc8850_lspprobe.py hw  [--set N]
    local/venv/bin/python tools/firmware/sc8850_lspprobe.py emu IMAGE.bin [--set N]
    local/venv/bin/python tools/firmware/sc8850_lspprobe.py both IMAGE.bin [--set N]     (表を並べて出す)

実機は EFX の設定が変わるか GS リセットまで試験のプログラムを持ち続ける (道具は最後に GS リセットを送る)。
語の欄 (tools/dsp/lsp_dis.py): ii (命令の番号 / 蓄えの源 / ERAM のビット)、rr (shift-5 のビット、リングのずれか即値 1-4
= 1 << 7 / 12 / 17 / 22、または特殊: 置き換えのビット 0x20 と枠)、cc (係数)。
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402
import sc8850_lspdump as D  # noqa: E402

LSPWRITE = 13
BASE, LAST = 0x0a, 0x16f          # プログラムの枠 (ホスト 0x80 + 枠)。枠組み (0-9、0x170-) はそのまま
RES0, RSTEP, NRES = 0x20, 4, 21   # 結果の升 0x20, 0x24, ... 0x70
MARK0, MARK1 = 0x123456, 0x2a5a5a
WORK = (0x08, 0x0c, 0x10, 0x14, 0x18)   # 作業の升 (順に使い回す)


def sx(v):
    v &= 0xffffff
    return v - (1 << 24) if v & 0x800000 else v


# ---- 語を作る処理
def mac(m, cc, acc='A', replace=False, store=None, shift5=False, absv=False):
    """acc (+)= R[m] * cc / 2^(7|5)。store 'A' / 'B' / 'Araw' は、先にその累算器の履歴 (3 つ前) を R[m] へ書く。"""
    op = 0xa0 if absv else ((0x20 if replace else 0) | (0x40 if acc == 'B' else 0))
    src = {None: 0, 'A': 0x08, 'B': 0x10, 'Araw': 0x18}[store]
    return ((op | src) << 16) | (((0x80 if shift5 else 0) | m) << 8) | (cc & 0xff)


def imm(k, cc, acc='A', replace=False):
    """acc (+)= (1 << (2 + 5k)) * cc >> 7, k = 1..4 (1 << 7 / 12 / 17 / 22)"""
    return mac(k, cc, acc, replace)


def special(slot, cc=0, src=None, replace=True, accB=False):
    s = {None: 0, 'A': 0x08, 'B': 0x10, 'Araw': 0x18}[src]
    return ((0xc0 | (0x20 if accB else 0) | s) << 16) | (((0x20 if replace else 0) | slot) << 8) | (cc & 0xff)


def fine(ucc, acc='A', replace=False):
    """imm50: acc (+)= (R[前の語のずれ] * ucc >> 7) >> 8 (源のない特殊な枠 0x10)"""
    return special(0x10, ucc, None, replace, accB=(acc == 'B'))


def store(m, src='A'):
    return mac(m, 0, 'A', False, src)


def build(x, acc='A'):
    """acc に x を残す語: x = 32768 c4 + 1024 c3 + 32 c2 + c1 (4 つの即値、|c| < 128)"""
    pre, r = [], x
    while abs(r) > 127 * 32768:          # 4.16 M を超えるなら、先に 1 << 22 の段を丸ごと
        c = 127 if r > 0 else -128
        pre.append(c)
        r -= c * 32768
    cs = []
    for unit in (32768, 1024, 32):
        c = round(r / unit)
        cs.append(c)
        r -= c * unit
    cs.append(r)
    assert all(-128 <= c <= 127 for c in cs), x
    ws = [imm(4, c, acc) for c in pre] + [imm(k, c, acc) for k, c in zip((4, 3, 2, 1), cs)]
    ws[0] |= (0x20 << 16)                # 最初の 1 つは置き換え
    return ws


class Prog:
    def __init__(self):
        self.w, self.names, self.nres = [], [], 0

    def emit(self, *ws):
        self.w += list(ws)

    def pad(self, n=2):
        self.w += [0] * n

    def result(self, name, src='A'):
        """src の履歴 (3 つ前) を次の結果の升に蓄える。欲しい値になるよう、呼ぶ側が前に詰め物を置く"""
        self.w.append(store(RES0 + RSTEP * self.nres, src))
        self.names.append(name)
        self.nres += 1
        assert self.nres <= NRES

    def words(self):
        assert BASE + len(self.w) <= LAST + 1, len(self.w)
        return self.w + [0] * (LAST + 1 - BASE - len(self.w))


def marker(p, v):
    p.emit(*build(v))
    p.pad(2)
    p.result(f'marker {v:#x}')


def set0():
    """掛け算と丸め、imm50、MUL、跳びの語の累算器への書き、飽和、abs"""
    p = Prog()
    marker(p, MARK0)
    for x, cc, s5 in ((-1, 1, False), (-255, 1, False), (-129, -1, False), (1000001, -3, False), (-1000001, -3, False),
                      (-1000001, 0x7f, True), (-77, -128, True)):
        p.emit(*build(x))
        p.pad(2)
        p.emit(mac(WORK[0], cc, 'A', True, 'A', shift5=s5))            # R[w] <- x; A = R[w] * cc
        p.pad(2)
        p.result(f'x={x} * {cc}/{32 if s5 else 128}')
    for x, ucc in ((-1, 0x80), (-300, 0x80), (300, 0xc0)):
        p.emit(*build(x))
        p.pad(2)
        p.emit(mac(WORK[1], 0, 'A', True, 'A'), fine(ucc, replace=True))   # A = (x * ucc >> 7) >> 8
        p.pad(2)
        p.result(f'fine x={x} ucc={ucc:#x}')
    # MUL: coef1 = c (特殊 0x14 は A の履歴を取る)、そのあと A = R[w] * coef1.hi >> 7 (+ lo)
    for x, c in ((-1000, 0x7d2000), (1000, 0x7d2000), (-3, 0x123456)):
        p.emit(*build(c))
        p.pad(2)
        p.emit(special(0x14, 0, 'A', replace=False))
        p.emit(*build(x))
        p.pad(2)
        p.emit(mac(WORK[2], 0, 'A', True, 'A'))                             # R[w] <- x
        p.emit(0x80 << 16 | (WORK[2] << 8) | 0x09)                         # A = R[w] * coef1.hi >> 7 (置き換え)
        p.emit(0x80 << 16 | (WORK[2] << 8) | 0x41)                         # A += R[w] * coef1.lo >> 7
        p.pad(2)
        p.result(f'mul x={x} coef1={c:#x}')
    # 跳びの語: jmp.neg A のあとの A (src = 3 つ前の A = x、cc = 跳び先のバイト)。跳び先 = 2 語先 (道は変わらない)
    for x, form in ((34, 'negA'), (-34, 'negA'), (34, 'nonnegB')):
        p.emit(*build(x, 'B' if form.endswith('B') else 'A'))
        if form.endswith('B'):
            p.emit(*build(51))
        p.pad(2)
        here = BASE + len(p.w)
        dest = here + 2 + (here % 2)
        slot = 0x0d if form.startswith('neg') else 0x0e
        p.emit(special(slot, (dest + 0x80) // 2, 'B' if form.endswith('B') else 'A'))
        p.pad(dest - here - 1 + 2)
        p.result(f'A after jump {form} src={x}')
        if form.endswith('B'):
            p.result(f'B after jump {form} src={x} (3 back)', 'B')
    # 蓄えた履歴の飽和: 2^23 + 5 を飽和ありと生で蓄える
    p.emit(*build(4194304), imm(4, 0x7f), imm(1, 5))   # 4194304 + 4161536 + 5
    p.pad(2)
    p.result('ASat of 8355845')
    marker(p, MARK1)
    return p


def set1():
    """蓄えと読みの時刻、同じ語での蓄え + 読み、imm50 単独、MUL の hi / lo を別々に"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):                     # x を新しい作業の升へ (A の履歴を蓄える)。升を返す
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    for d in (1, 2, 3):             # 蓄えの d 語後に A = R[w] * 1.0 で読む
        w = put(-5000 - d)
        p.pad(d - 1)
        p.emit(mac(w, 0x20, 'A', True, None, shift5=True))
        p.pad(2)
        p.result(f'read R[w] {d} after its store (x={-5000 - d})')
    p.emit(*build(-7007))           # 1 語で蓄え + 読み
    p.pad(2)
    w = next(cells)
    p.emit(mac(w, 0x20, 'A', True, 'A', shift5=True))
    p.pad(2)
    p.result('one word: R[w] <- A (-7007); A = R[w] * 1.0')
    for x, ucc in ((-300, 0x80), (300, 0x80), (300, 0xc0), (300, 0x40), (-1000001, 0x80)):
        w = put(x)
        p.pad(3)
        p.emit(mac(w, 0, 'A', True), fine(ucc, replace=True))     # A = R[w] * 0; A = fine(R[w])
        p.pad(2)
        p.result(f'fine x={x} ucc={ucc:#x}')
    for x, c, lo in ((-1000, 0x7d2000, False), (-1000, 0x7d2000, True), (1000000, 0x400000, False), (1000000, 0x400000, True)):
        w = put(x)
        p.emit(*build(c))
        p.pad(2)
        p.emit(special(0x14, 0, 'A', replace=False))
        p.pad(3)
        p.emit(0x80 << 16 | (w << 8) | (0x41 if lo else 0x09) | (0x08 if lo else 0))   # 置き換え (hi) / 置き換え (lo)
        p.pad(2)
        p.result(f'mul {"lo" if lo else "hi"} x={x} coef1={c:#x}')
    marker(p, MARK1)
    return p


def set2():
    """純正の形だけ (特殊な語は rr のビット 0x40 を持つ): 同じ升への MAC のあとの imm50、coef1 + MUL、跳び"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    S = lambda slot, cc=0, src=None, acc='A': ((0xc0 | (0x20 if acc == 'B' else 0) | {None: 0, 'A': 8, 'B': 0x10, 'Araw': 0x18}[src]) << 16) | ((0x40 | slot) << 8) | (cc & 0xff)
    for x, cc, ucc in ((-300, 0x7f, 0xc0), (300, 0x7f, 0xc0), (-300, 0xff, 0x80), (300, 0xff, 0x80), (-1000001, 0x7f, 0xc0)):
        w = put(x)
        p.pad(3)
        p.emit(mac(w, cc, 'A', True), S(0x10, ucc))        # A = R[w] * cc / 128; A += fine (純正の c050..)
        p.pad(2)
        p.result(f'stock blocker term x={x} cc={cc:#x} fine={ucc:#x}')
    for x, c in ((-1000, 0x7d2000), (1000000, 0x400000), (-3, 0x123456)):
        w = put(x)
        p.emit(*build(c))
        p.pad(2)
        p.emit(S(0x14, 0, 'A'))                             # coef1 A (純正の c854..)
        p.pad(3)
        p.emit(0x80 << 16 | (w << 8) | 0x09, 0x80 << 16 | (w << 8) | 0x41)   # A = R[w] * coef1.hi >> 7; A += .lo
        p.pad(2)
        p.result(f'stock mul x={x} coef1={c:#x}')
    for x, form in ((34, 'negA'), (-34, 'negA'), (34, 'nonnegA'), (34, 'nonnegB')):
        acc = 'B' if form.endswith('B') else 'A'
        p.emit(*build(x, acc))
        if acc == 'B':
            p.emit(*build(51))
        p.pad(2)
        here = BASE + len(p.w)
        dest = here + 2 + (here % 2)
        p.emit(S(0x0d if form.startswith('neg') else 0x0e, (dest + 0x80) // 2, acc))
        p.pad(dest - here - 1 + 2)
        p.result(f'A after stock jump {form} src={x}')
    # 特殊な語は源を R[rr & 0x7f] へ蓄えるか? A = 4321 で coef2 A (c855..)、そのあと R[0x55] を読む
    p.emit(*build(4321))
    p.pad(2)
    p.emit(S(0x15, 0, 'A'))
    p.pad(1)
    p.emit(mac(0x55, 0x20, 'A', True, None, shift5=True))
    p.pad(2)
    p.result('R[0x55] after coef2 A (A = 4321)')
    marker(p, MARK1)
    return p


def set3():
    """abs の MAC、累算器の範囲 (24 ビットを超える)、飽和あり / 生の蓄え、MUL の符号反転、B の累算器"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    W = lambda ii, w, cc, s5=False: (ii << 16) | (((0x80 if s5 else 0) | w) << 8) | (cc & 0xff)
    for x in (-1000, 1000):                                           # abs: A = |R[w] * -1.0|  (a0 .. 80)
        w = put(x)
        p.pad(1)
        p.emit(W(0xa0, w, 0x80))
        p.pad(2)
        p.result(f'abs(x * -1.0) x={x}')
    w = put(3000000)                                                  # A = x * -4.0 = -12 M (24 ビットを超える)
    p.pad(1)
    p.emit(W(0x20, w, 0x80, True))
    p.pad(2)
    p.result('ASat of 3 M * -4.0')
    p.result('ASat of 3 M * -4.0, one word later')
    p.emit(W(0x20, w, 0x80, True))
    p.pad(2)
    p.result('Araw of 3 M * -4.0', 'Araw')
    p.emit(W(0x20, w, 0x80, True), W(0x00, w, 0x7f, True))            # -12 M + 11.9 M: 範囲に戻るか?
    p.pad(2)
    p.result('3M * -4.0 + 3M * 3.97 (ASat)')
    p.emit(W(0x20, w, 0x80, True), W(0x00, w, 0x80, True), W(0x00, w, 0x80, True))   # -36 M
    p.pad(2)
    p.result('3M * -12 (ASat)')
    p.emit(W(0x20, w, 0x80, True), W(0x00, w, 0x80, True), W(0x00, w, 0x80, True))
    p.pad(2)
    p.result('3M * -12 (Araw)', 'Araw')
    w2 = put(-2000)
    p.pad(1)
    p.emit(W(0xa0, w, 0x80, True), W(0x00, w2, 0x20, True))          # abs(-12 M) + (-2000)
    p.pad(2)
    p.result('abs(3M * -4) - 2000')
    for x, c, cc in ((-1000, 0x7d2000, 0x0c), (-1000, 0x7d2000, 0x44), (1000000, 0x400000, 0x0c)):
        w = put(x)
        p.emit(*build(c))
        p.pad(2)
        p.emit(((0xc8) << 16) | (0x54 << 8))                          # coef1 A
        p.pad(3)
        p.emit(*build(777))
        p.emit(0x80 << 16 | (w << 8) | cc)
        p.pad(2)
        p.result(f'mul cc={cc:#x} x={x} coef1={c:#x} (A was 777)')
    w = put(-123456)                                                  # B: B = x * 0.5; B += x * 1.0 (shift5)
    p.pad(1)
    p.emit(W(0x60, w, 0x40), W(0x40, w, 0x20, True))
    p.pad(2)
    p.result('B = x/2 + x, x = -123456', 'B')
    marker(p, MARK1)
    return p


def set4():
    """MUL: 係数の読み込みと MUL の間に何が走るかで変わるか、それと符号反転の印は?"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    for cc, between in ((0x09, False), (0x0c, False), (0x0d, False), (0x09, True), (0x0c, True), (0x08, True), (0x08, False)):
        w = put(1000000)
        p.emit(*build(0x400000))
        p.pad(2)
        p.emit((0xc8 << 16) | (0x54 << 8))                            # coef1 A
        p.pad(3)
        if between:
            p.emit(*build(777))
        p.emit(0x80 << 16 | (w << 8) | cc)
        p.pad(2)
        p.result(f'mul cc={cc:#04x} x=1e6 coef1=0x400000{" after A=777" if between else ""}')
    marker(p, MARK1)
    return p


def set5():
    """MUL の cc のビット 0: coef1 = 0x400000、coef2 = 0x200000 (両方を設定)、x = 1e6 か -1e6。ビット 0 が 0 の純正の cc の形"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    p.emit(*build(0x400000))
    p.pad(2)
    p.emit((0xc8 << 16) | (0x54 << 8))                                # coef1 A = 0x400000
    p.emit(*build(0x200000))
    p.pad(2)
    p.emit((0xc8 << 16) | (0x55 << 8))                                # coef2 A = 0x200000 (両方とも周の間ずっと保つ)
    for cc, x, sh5 in ((0x08, 1000000, False), (0x0a, 1000000, False), (0x0e, 1000000, False), (0x0a, -1000000, False),
                       (0x0e, 1000000, True), (0x02, 1000000, False), (0x42, 1000000, False), (0x46, 1000000, False),
                       (0x0b, 1000000, False), (0x43, 1000000, False), (0x41, 1000000, False), (0x40, 1000000, False)):
        w = put(x)
        p.emit(*build(100))
        p.emit(0x80 << 16 | (((0x80 if sh5 else 0) | w) << 8) | cc)
        p.pad(2)
        p.result(f'mul cc={cc:#04x}{" s5" if sh5 else ""} x={x} (A was 100)')
    marker(p, MARK1)
    return p


def set6():
    """係数 0 の語のあとの純正の imm50 (c050..): R[前のずれ] を読むか、掛け算器の最後の
    被演算数を読むか? 直前に B へのおとりの MAC が 7777 * 1.0 を読む"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    def put(x):
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        return w
    decoy = put(-777700)
    FINE = lambda ucc: (0xc0 << 16) | (0x50 << 8) | ucc               # A += fine (純正の形)
    for x, prev, ucc in ((300000, 'A = R*0', 0x80), (300000, 'A = R*0', 0xc0), (300000, 'A = 0; A += R*0', 0x80),
                         (300000, 'A = R*1/128', 0x80), (300000, 'A = #1<<22*0', 0x80), (300000, 'A = #1<<22*0', 0x20),
                         (300000, 'A = #1<<12*1', 0x80), (300000, 'A = R*0 no decoy', 0x80)):
        w = put(x)
        p.pad(3)
        if 'no decoy' not in prev:
            p.emit(mac(decoy, 0x20, 'B', True, None, shift5=True))  # B = decoy * 1.0 (掛け算器の被演算数 -777700)
        if prev.startswith('A = R*0'):
            p.emit(mac(w, 0, 'A', True))
        elif prev == 'A = 0; A += R*0':
            p.emit(imm(1, 0, 'A', True), mac(w, 0, 'A', False))
        elif prev == 'A = R*1/128':
            p.emit(mac(w, 1, 'A', True))
        elif prev == 'A = #1<<22*0':
            p.emit(imm(4, 0, 'A', True))
        else:
            p.emit(imm(2, 1, 'A', True))
        p.emit(FINE(ucc))
        p.pad(2)
        p.result(f'fine {ucc:#04x} after "{prev}" (x={x})')
    marker(p, MARK1)
    return p


def ctrl_words(base):
    """ii のビット 0-2 で ERAM の基点を表す詰め物の語 6 つ (1 つ 3 ビット、6 つ目は奇数のときだけ)"""
    cs = [(base >> (3 * i)) & 7 for i in range(6)]
    assert cs[5] & 1 or cs[5] == 0
    return [c << 16 for c in cs]


def set7():
    """ERAM: 標本ごとに基点 B へ X を書き (c850.. eram.write A、アドレスは pc - 8 の後の 6 語から)、
    d 標本後に基点 B + d で読み戻す (c8fa20: A = ERAM * 1.0、アドレスは pc - 12 の後の 6 語から)"""
    p = Prog()
    marker(p, MARK0)
    for k, (x, d) in enumerate(((123457, 1), (-123457, 1), (15, 1), (-15, 1), (-1, 1), (1, 1), (8388607, 1),
                                (-8388608, 1), (-123457, 7), (-123457, 300))):
        base = 0x1000 * (k + 1)
        p.emit(*build(x))                                   # A = x (4 語)
        p.emit(0, *ctrl_words(base), 0)                     # 書きの始まり (pc - 8)、アドレスの語 6 つ、pc - 1
        p.emit((0xc8 << 16) | (0x50 << 8))                  # eram.write A (A の履歴: x)
        p.emit(0, *ctrl_words(base + d), 0, 0, 0, 0, 0)     # 読みの始まり (pc - 12)、アドレスの語 6 つ、さらに 5 つ
        p.emit((0xc8 << 16) | (0xfa << 8) | 0x20)           # A = eram.read0 * 1.0
        p.pad(2)
        p.result(f'ERAM x={x} read {d} later')
    marker(p, MARK1)
    return p


def set8():
    """ERAM: 書いてから何標本で読み戻せるか (d = 1..8) と、長い遅れ (大きさ / 折り返し): 基点 0 に
    x = -123457 を 1 回書き、0 + d で読む"""
    p = Prog()
    marker(p, MARK0)
    p.emit(*build(-123457))
    p.emit(0, *ctrl_words(0), 0)
    p.emit((0xc8 << 16) | (0x50 << 8))
    ds = (0, 1, 2, 3, 4, 5, 6, 8, 64, 300, 4096, 0x4001, 0x7ff1, 0x8001, 0xc001)
    for d in ds:
        p.emit(0, *ctrl_words(d), 0, 0, 0, 0, 0)
        p.emit((0xc8 << 16) | (0xfa << 8) | 0x20)
        p.pad(2)
        p.result(f'ERAM read base {d:#x} (x=-123457 at base 0)')
    marker(p, MARK1)
    return p


MARK_READ, MARK_WRITE = 2, 6             # ERAM のアドレスを始める語の ii のビット 0-2 (純正のプログラム)


ERAM_TAIL = [0, 0, 0, 0, 0]


def eram_read(p, base, cc=0x20, replace=True, mark=MARK_READ):
    p.emit(mark << 16, *ctrl_words(base), *ERAM_TAIL)
    p.emit((0xc8 << 16) | (((0xe0 if replace else 0xc0) | 0x1a) << 8) | cc)   # A (+)= eram.read0 * 1.0 (shift 5)


def eram_write(p, base):
    """pc で eram.write A、アドレスの語は pc - 8 の後 (A の 3 つ前の履歴を書く)"""
    p.emit(MARK_WRITE << 16, *ctrl_words(base), 0)
    p.emit((0xc8 << 16) | (0x50 << 8))


def set9(tests=((0x1000, (1, 2, 3, 7, 300, 0x4000)), (0x9000, (1, 5)))):
    """動くデータで ERAM のアドレスを見る: ERAM に数え役 (基点 B: 標本ごとに v = read(B + 1) + 16 なので、升は
    標本の数を持つ)、そのあと B + d で読んで数え役を引く: 読みが d 標本前の書きを見ていれば -16 d"""
    p = Prog()
    marker(p, MARK0)
    c = 0x08
    for B, ds in tests:
        eram_read(p, B + 1)                    # A = v(t - 1)
        p.emit(imm(1, 16))                     # A += 16
        p.pad(2)
        p.emit(store(c))                       # R[c] <- v(t)
        eram_write(p, B)                       # ERAM[B] <- v(t)  (履歴: 同じ A)
        for d in ds:
            eram_read(p, B + d)
            p.emit(mac(c, 0x80, 'A'))          # A += R[c] * -1.0
            p.pad(2)
            p.result(f'ERAM base {B:#x} + {d}: read - counter (want {-16 * d})')
        c += 1
    marker(p, MARK1)
    return p


def set10(layout='emu', ds=(1, 2, 3, 5, 7, 8, 9, 16, 64, 513, 4097)):
    """ERAM の読みのアドレス。数え役 1 つ (基点 0x2000)、配置ごとにアドレスの桁を置いて 0x2000 + d で読む:
    'emu' = 語 pc-11 .. pc-6 (エミュの決まり)、'near' = pc-6 .. pc-1"""
    p = Prog()
    marker(p, MARK0)
    B, c = 0x2000, 0x08
    eram_read(p, B + 1)
    p.emit(imm(1, 16))
    p.pad(2)
    p.emit(store(c))
    eram_write(p, B)
    for d in ds:
        if layout == 'emu':
            eram_read(p, B + d)
        else:
            p.emit(MARK_READ << 16, 0, 0, 0, 0, 0, *ctrl_words(B + d))
            p.emit((0xc8 << 16) | (0xfa << 8) | 0x20)
        p.emit(mac(c, 0x80, 'A'))
        p.pad(2)
        p.result(f'{layout}: base +{d}: (read - counter) / -16')
    marker(p, MARK1)
    return p


def set13():
    """tap2+coef1 (d853..): coef1 = 生の A の下 10 ビット << 13 (エミュ)。A = R[w] * coef1.hi >> 7 (+ .lo)、R[w] = 2^20"""
    p = Prog()
    marker(p, MARK0)
    w = 0x08
    p.emit(*build(1 << 20))
    p.pad(2)
    p.emit(store(w))
    for f in (0, 1, 0x80, 0x1ff, 0x200, 0x3ff, 0x155):
        p.emit(*build((0x123 << 10) | f))
        p.pad(2)
        p.emit(0xd85300)                                  # tap2+coef1 Araw
        p.pad(3)
        p.emit(0x80 << 16 | (w << 8) | 0x09, 0x80 << 16 | (w << 8) | 0x41)
        p.pad(2)
        p.result(f'2^20 * coef1 from frac {f:#x}')
    marker(p, MARK1)
    return p


CASES14 = ((-5, 0x55, 0x86), (-4, 0x55, 0x86), (-2, 0x55, 0x86), (-1, 0x55, 0x86), (5, 0x55, 0x86), (-5, 0x55, None),
           (-1, 0x01, None), (-5, 0x7f, None), (-300, 0x55, 0x86), (-5, 0x00, 0x86), (-77, 0x55, 0x86))
CASES15 = tuple((x, 0, lo) for x, lo in ((-1, 0x86), (-2, 0x86), (-100, 0x86), (-244, 0x86), (-245, 0x86), (-300, 0x86),
                (-1000, 0x86), (-32768, 0x86), (-100000, 0x86), (1000, 0x86), (100000, 0x86), (-1, 0xff), (-1000, 0xff),
                (-100000, 0xff), (-1, 0x01), (-100000, 0x01), (-100000, 0x80), (100000, 0x80), (-2000000, 0x80)))
CASES21 = tuple((x, hi, None) for x, hi in ((-25, 0x7b), (-24, 0x7b), (-26, 0x7b), (-100, 0x7b), (-5, 0x55), (-25, 0x55),
                                             (-25, 0x7f), (-1, 0x7b), (25, 0x7b), (-25, 0x40), (-3, 0x7b), (-7, 0x70)))
CASES16 = tuple((x, 0x55, 0x86) for x in (-3, -6, -7, -8, -9, -10, -11, -12, -16, -64, -127, -128, -129, -200, -1000, -10000,
                                          -100000, 3, 4))


def set14(cases=None):
    """負の小さな値を hi + 下のバイトの係数の組に通す (PH / Rotary のフィードバックのフィルター 0x02a / 0x02b: 0x55 +
    下 0x86、その 0x02e: 0x7f)。第 89 回: エミュは積ごとに切り下げて -5 で止まり、実機は 0 まで減衰する"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    for x, hi, lo in cases or CASES14:
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        p.pad(3)
        p.emit(mac(w, hi, 'A', True))
        if lo is not None:
            p.emit(fine(lo) | 0x4000)           # 純正の形 c050.. (rr のビット 0x40)
        p.pad(2)
        p.result(f'x={x} * hi {hi:#x}' + (f' + lo {lo:#x}' if lo is not None else ''))
    marker(p, MARK1)
    return p


SEQ17 = ((-20, 'imm'), (-20, 'mac+lo+imm'), (100, 'mac+lo+imm'), (-20, 'lo+imm'), (-20, 'imm2'), (-20, 'imm k3'),
         (-20, 'lo+0+imm'), (-20, 'lo+0+0+imm'), (-20, 'lo+immk2'), (-20, 'lo+immk4'), (-20, 'lo+mac'), (-20, 'lo0+imm'),
         (-20, 'imm+lo'), (-20, 'imm1+imm'))


def set17():
    """下のバイトの語のあとの即値の足し算 (第 89 回の偏りの語: PH / Rotary 0x01e-0x023 = A += R * -0.93、下のバイト 0x70、
    A += 1 << 7 * 4、-、store): x のあとにその並び、足し算の 1 / 2 / 3 語後に A の履歴を蓄える"""
    p = Prog()
    marker(p, MARK0)
    cells = iter(range(0x08, 0x1f))
    for x, seq in SEQ17:
        w = next(cells)
        p.emit(*build(x))
        p.pad(2)
        p.emit(store(w))
        p.pad(3)
        p.emit(mac(w, 0x20, 'A', True, shift5=True))          # A = x
        if seq == 'imm':
            p.emit(imm(1, 4))
        elif seq == 'imm2':
            p.emit(imm(1, 4), imm(1, 4))
        elif seq == 'imm k3':
            p.emit(imm(2, 4))
        elif seq == 'lo+imm':
            p.emit(fine(0x70) | 0x4000, imm(1, 4))
        elif seq == 'lo+0+imm':
            p.emit(fine(0x70) | 0x4000, 0, imm(1, 4))
        elif seq == 'lo+0+0+imm':
            p.emit(fine(0x70) | 0x4000, 0, 0, imm(1, 4))
        elif seq == 'lo+immk2':
            p.emit(fine(0x70) | 0x4000, imm(2, 4))
        elif seq == 'lo+immk4':
            p.emit(fine(0x70) | 0x4000, imm(4, 4))
        elif seq == 'lo+mac':
            p.emit(fine(0x70) | 0x4000, mac(w, 0x20, shift5=True))
        elif seq == 'lo0+imm':
            p.emit(fine(0x00) | 0x4000, imm(1, 4))
        elif seq == 'imm+lo':
            p.emit(imm(1, 4), fine(0x70) | 0x4000)
        elif seq == 'imm1+imm':
            p.emit(imm(1, 0), imm(1, 4))
        else:
            p.emit(mac(w, 0x89), fine(0x70) | 0x4000, imm(1, 4))
        p.pad(2)
        p.result(f'x={x} {seq}')
    marker(p, MARK1)
    return p


def set18():
    """MUL の書き戻しの時刻 (第 89 回: PH / Rotary の 0x044-0x046 の MUL の直後に置いた A = R[c] が、実機で約 4096
    高く出た): coef1 = c、x を作業の升に、A = x * coef1.hi (+ .lo)、続いて 0 の語を n 個、続いて A = 5 (置き換え) と
    A += 3。そのあと A の履歴を蓄える"""
    p = Prog()
    marker(p, MARK0)
    c, x = 0x400000, 1000
    p.emit(*build(c))
    p.pad(2)
    p.emit(special(0x14, 0, 'A', replace=False))
    w = 0x08
    p.emit(*build(x))
    p.pad(2)
    p.emit(store(w))
    p.pad(3)
    for lo in (False, True):
        for gap in (0, 1, 2, 3):
            p.emit(0x80 << 16 | (w << 8) | 0x09)                   # A = R[w] * coef1.hi >> 7 (置き換え)
            if lo:
                p.emit(0x80 << 16 | (w << 8) | 0x41)               # A += R[w] * coef1.lo >> 7
            p.pad(gap)
            p.emit(imm(1, 5, replace=True), imm(1, 3))
            p.pad(2)
            p.result(f'mul{"+lo" if lo else ""}, {gap} gap, A = 5; A += 3')
    for gap in (0, 1, 2):                                          # PH / Rotary 0x045 / 0x046 の即値を被演算数にする MUL
        p.emit(imm(1, 0, replace=True), 0x80 << 16 | (2 << 8) | 0x01, 0x80 << 16 | (2 << 8) | 0x41)
        p.pad(gap)
        p.emit(imm(1, 5, replace=True), imm(1, 3))
        p.pad(2)
        p.result(f'A = 0; A += #1<<12 * coef1 (hi, lo), {gap} gap, A = 5; A += 3')
    marker(p, MARK1)
    return p


def set19(srcs=('A',)):
    """小さな値での、A から (c850 00) と B から (d050 00) の ERAM の書きの丸め (第 90 回: GTR Multi 3 の 672 ms の
    ディレイは B から書き、実機では -384 / -128 を保つが、エミュは -272 を保つ): 標本ごとに基点へ x を書き、
    1 標本後に読み戻す (第 88 回の形: ERAM のビット 6 / 2 の始まりの語)"""
    p = Prog()
    marker(p, MARK0)
    k = 0
    for src in srcs:
        for x in (-272, -100, -17, -1, 17, 272, -1000, 3000):
            base = 0x0800 * (k + 1)
            k += 1
            p.emit(*build(x, src))
            p.pad(2)
            p.emit(MARK_WRITE << 16, *ctrl_words(base), 0)
            p.emit(((0xd0 if src == 'B' else 0xc8) << 16) | (0x50 << 8))      # eram.write A / B
            eram_read(p, base + 1)
            p.pad(2)
            p.result(f'ERAM write {src} x={x}')
    marker(p, MARK1)
    return p


SETS = {0: set0, 1: set1, 2: set2, 3: set3, 4: set4, 5: set5, 6: set6, 7: set7, 8: set8, 9: set9, 10: set10, 13: set13, 14: set14, 15: lambda: set14(CASES15), 16: lambda: set14(CASES16), 17: set17, 21: lambda: set14(CASES21), 18: set18, 19: set19, 20: lambda: set19(('B',)),
        11: lambda: set10('near'), 12: lambda: (globals().__setitem__('ERAM_TAIL', [0, 0, 0, 0x601e00, 0xe05000]), set10())[1]}


CONFIG = 0x3fff          # 設定のレジスターを書く LSPWRITE のアドレス
WRAP_CONFIG = None       # プログラムの読み込みの前後の (止める, 動かす) 設定の語、例 (0x1021, 0x1001)。None = 触らない


def messages(p):
    words = p.words()
    items = [(0x80 + BASE + k, w) for k, w in enumerate(words)]
    if WRAP_CONFIG:
        items = [(CONFIG, WRAP_CONFIG[0])] + items + [(CONFIG, WRAP_CONFIG[1])]
    out = []
    for i in range(0, len(items), 12):
        out.append(H.dt1(LSPWRITE, b''.join(H.sept(a, 2) + H.sept(w, 4) for a, w in items[i:i + 12])))
    return out


def gs_reset():
    return D.gs(0x40007f, [0])


def decode_hw(ring, n):
    """実機の吸い出しからの結果 k (番号 i <-> ずれ 2i + c)"""
    idx = [i for i in range(128) if sx(ring[i]) == MARK0]
    if not idx:
        return None
    i0 = idx[0]
    off0 = 0x21 if len(idx) > 1 and (idx[1] - idx[0]) % 64 == 1 else 0x22
    out = []
    for k in range(n):
        lo = RES0 + RSTEP * k + 1
        for off in (lo, lo + 1, lo + 2):
            if (off - off0) % 2 == 0:
                out.append(sx(ring[(i0 + (off - off0) // 2) % 128]))
                break
    return out


def decode_sweep(vals, n):
    """掃きからの結果 k (アドレス 0 を 1 標本に 1 回読む = 1 回の読みごとにリングのずれを順に): 結果 k のために書いた升
    (ずれ RES0 + 4k) を、目印 0 の並びが始まる所から数える。結果のほかの 3 升は
    特殊な語に上書きされうる (実機では源を R[rr & 0x7f] へ蓄える)"""
    v = [sx(x) for x in vals]
    for i in range(1, len(v) - RSTEP * n):
        if v[i] == MARK0 and v[i - 1] != MARK0:
            return [v[i + RSTEP * k] for k in range(n)]
    return None


def efx_type(t):
    return D.gs(0x400300, [t >> 8, t & 0xff])


SETUP_TYPE = 0x0150     # Stereo Delay: ファームはこれのために LSP の設定を 0x1001 (ERAM オン) にする。Thru では 0x0001


def run_hw(p):
    H.talk([gs_reset(), efx_type(SETUP_TYPE)], listen=0.5)
    H.talk(messages(p), listen=0.5)
    H.talk([H.dt1(D.LSPDUMP, bytes([1]))], listen=0.5)
    vals = []
    for i in range(0, 512, 64):
        vals += D.P.peek_values(H.talk(D.peeks(512)[i // 4:(i + 64) // 4], listen=0.5)) or []
    H.talk([gs_reset()], listen=0.3)
    return decode_sweep(vals, p.nres) if len(vals) == 512 else None


def run_emu(p, image):
    import xp_probe as X
    import sc8850_bench as B
    import numpy as np
    roms = B.emu_roms(image)
    d = os.path.dirname(roms)
    lines = ['wait 320000', f'midip 0 {gs_reset().hex(" ")}', 'wait 16000', f'midip 0 {efx_type(SETUP_TYPE).hex(" ")}', 'wait 16000']
    lines += sum([[f'midip 0 {m.hex(" ")}', 'wait 1600'] for m in messages(p)], []) + ['wait 3200', f'lspring {d}/ring.bin']
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(d, 't')], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    r = np.fromfile(os.path.join(d, 'ring.bin'), np.int32)[:128]
    return [int(r[RES0 + RSTEP * k + 2]) for k in range(p.nres)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hw', 'emu', 'both'])
    ap.add_argument('image', nargs='?')
    ap.add_argument('--set', type=int, default=0)
    ap.add_argument('--config', help='読み込みの前後の 止める,動かす 設定の語 (16 進)、例 1021,1001')
    a = ap.parse_args()
    global WRAP_CONFIG
    if a.config:
        WRAP_CONFIG = tuple(int(x, 16) for x in a.config.split(','))
    p = SETS[a.set]()
    hw = run_hw(p) if a.mode in ('hw', 'both') else None
    emu = run_emu(p, a.image) if a.mode in ('emu', 'both') else None
    for k, name in enumerate(p.names):
        h = hw[k] if hw else None
        e = emu[k] if emu else None
        flag = '' if h is None or e is None or h == e else '   <-- 違う'
        print(f'{k:2d} {name:40s} hw {h if h is not None else "-":>10} emu {e if e is not None else "-":>10}{flag}')


if __name__ == '__main__':
    main()
