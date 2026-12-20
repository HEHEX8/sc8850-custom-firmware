#!/usr/bin/env python3
"""SERV を速くする (不具合候補 #15)。すべて空きのプログラム・フラッシュ 0x2b4000 に置く:
  0x21f588 (1 巡に 256 枠): 68 B の状態の写し (voice + 28 <-> 0x1004c7a) は内蔵 ROM のバイトの
           写し 0x840 を使っていた (作業域は 2 バイト境界にしか揃っていない)。今は XTRCT を使う long のアクセス (DRAM への
           アクセスは 136 回でなく 35 回)。空の枠 (状態 +2 = 0) は割り込みを止めずに飛ばす (バイトの読みに
           止めは要らない)。ほかの枠には元の頭を動かす。
  0x21f118 (ボイスごと): 248 B の写し (voice + 12 <-> 0x1004b78) は内蔵 ROM の long のループ 0x820 へ行っていた。
           今は ROM 自身の展開した写し (0x780 の入口 0x796 / 0x79e) で 64 + 64 + 64 + 56 B。
レジスターの使い方は元と同じ (R0 と R1 は壊す、R2 / R3 は保つ)。作業域の番地は
内蔵 ROM の中の定数なので (0xb7a8 が 0x1004b78 を返す)、写しそのものは除けない。

    local/venv/bin/python tools/custom/sc8850_fastcopy.py > patch.txt   (xptrace 'progpatch' lines)
"""
ORG = 0x2b4000            # 空きのプログラム・フラッシュ (Build 0004 は 0x2b1fff まで使う)
COPY68 = ORG
COPY248R = ORG + 0x140    # 内蔵 ROM の展開した写しで 248 B (0x780 の入口 0x796 = 64 B、0x79e = 56 B)
SLOT_STUB = ORG + 0x180
END = ORG + 0x1c0
# (248 B の写しをプログラム・フラッシュで展開すると、内蔵 ROM のループより遅かった: デモ曲 1 で CPU の 15.4 -> 16.9 %。
# フラッシュからの命令の読みがループより高くつく。今は ROM の展開したコードを通す。
# これらをチップの中の RAM から動かすことはできない: SH7016 は 3 KB (0xfffff000-0xfffffbff) で、全て
# RTOS が使う (TCB と、0xfffffbf4 の SERV のものまでのタスクのスタック)。0xfffffc00- は予約で、触ると例外になる。)
LITERALS = {0x21f650: COPY68, 0x21f2b0: COPY248R, 0x21f364: COPY248R}


def copy68_xtrct():
    """4 バイト境界と 2 バイト境界のバッファーの間 (どちら向きでも) で 68 B を long のアクセスで写す: 揃った long の
    読み、半語ずらすための XTRCT (Rm:Rn の中ほどの 32 ビット)、揃った long の書き。68 + 68 回のバイトのアクセスの代わりに
    読み 17-18 回と書き 17 回。dst = 2 mod 4 の場合 (写し込み): S0..S16 = 元の long、
    dst には hi(S0)、次に k = 0..15 で (lo(Sk) << 16 | hi(Sk+1))、最後に lo(S16)。dst = 0 mod 4 の場合 (写し
    出し): L0..L17 = src - 2 からの long (両側に 2 バイトずつ余分に読む。RAM だけ)、dst k = lo(Lk) << 16 | hi(Lk+1)。"""
    w, labels, fix = [], {}, []

    def xt(cur, nxt, k):        # 次の long を読み、今のものと合わせ、4k(r1) に書く
        return [0x6026 | (nxt << 8),               # mov.l @r2+,r<nxt>
                0x6503 | (nxt << 4),               # mov r<nxt>,r5
                0x250d | (cur << 4),               # xtrct r<cur>,r5
                0x1150 | k]                        # mov.l r5,@(4k,r1)
    w += [0x2f26, 0x2f36, 0x2f46, 0x2f56]          # push r2, r3, r4, r5
    w += [0x6013, 0xc802]                          # mov r1,r0 ; tst #2,r0
    fix.append((len(w), 'B'))
    w.append(0x8900)                               # bt caseB (dst が 4 バイト境界)
    # 場合 A: dst = 2 mod 4、src は 4 バイト境界
    w += [0x6326,                                  # mov.l @r2+,r3        S0
          0x6033, 0x4029,                          # mov r3,r0 ; shlr16 r0
          0x2101, 0x7102]                          # mov.w r0,@r1 ; add #2,r1
    cur, nxt = 3, 4
    for k in range(16):
        w += xt(cur, nxt, k)
        cur, nxt = nxt, cur
    w += [0x7140, 0x2101 | (cur << 4)]             # add #64,r1 ; mov.w r<S16>,@r1
    fix.append((len(w), 'X'))
    w += [0xa000, 0x0009]                          # bra exit ; nop
    labels['B'] = len(w)
    w += [0x72fe, 0x6326]                          # add #-2,r2 ; mov.l @r2+,r3   L0
    cur, nxt = 3, 4
    for k in range(17):
        if k == 16:
            w.append(0x7140)                       # add #64,r1
        w += xt(cur, nxt, k % 16)
        cur, nxt = nxt, cur
    labels['X'] = len(w)
    w += [0x65f6, 0x64f6, 0x63f6, 0x000b, 0x62f6]  # pop r5, r4, r3 ; rts ; pop r2
    for at, lab in fix:
        d = (labels[lab] - (at + 2))
        assert 0 <= d < 256
        w[at] |= d if w[at] & 0xf000 == 0x8000 else d & 0xfff
    return w


def copy248_rom():
    """248 B = 64 + 64 + 64 + 56 を、0x780 の内蔵 ROM の展開した long の写しで (大きさの振り分けの先から
    入る。それは 'rts ; mov.l @r15+,r3' で終わるので、各 jsr の遅延スロットで r3 を積む)。読みと
    書きは前と同じだが、0x820 のループの long ごとの比較 / 分岐がなく、命令の読みは
    内蔵 ROM に留まる。基点は 4 バイト境界。リテラルは末尾。"""
    w = [0x4f22, 0x2f36, 0x2f26]                    # sts.l pr,@-r15 ; push r3, r2
    lits = []

    def lit(v):
        lits.append((len(w), v))
        w.append(0xd300)                            # mov.l @(lit,pc),r3
    lit(0x796)
    for _ in range(3):
        w += [0x430b, 0x2f36, 0x7140, 0x7240]       # jsr @r3 ; push r3 (delay) ; add #64,r1 ; add #64,r2
    lit(0x79e)
    w += [0x430b, 0x2f36]                           # jsr @r3 ; push r3 (delay): 56 B
    w += [0x62f6, 0x63f6, 0x4f26, 0x000b, 0x0009]   # pop r2, r3 ; lds.l @r15+,pr ; rts ; nop
    if len(w) % 2:
        w.append(0x0009)
    pool = len(w)
    for k, (at, v) in enumerate(lits):
        slot = pool + 2 * k
        disp = (2 * slot - ((2 * at) & ~3) - 4) // 4
        assert 0 <= disp < 256
        w[at] |= disp
        w += [v >> 16, v & 0xffff]
    return w


def copy248_rom():
    """248 B = 64 + 64 + 64 + 56 を、0x780 の内蔵 ROM の展開した long の写しで (大きさの振り分けの先から
    入る。それは 'rts ; mov.l @r15+,r3' で終わるので、各 jsr の遅延スロットで r3 を積む)。読みと
    書きは前と同じだが、0x820 のループの long ごとの比較 / 分岐がなく、命令の読みは
    内蔵 ROM に留まる。基点は 4 バイト境界。リテラルは末尾。"""
    w = [0x4f22, 0x2f36, 0x2f26]                    # sts.l pr,@-r15 ; push r3, r2
    lits = []

    def lit(v):
        lits.append((len(w), v))
        w.append(0xd300)                            # mov.l @(lit,pc),r3
    lit(0x796)
    for _ in range(3):
        w += [0x430b, 0x2f36, 0x7140, 0x7240]       # jsr @r3 ; push r3 (delay) ; add #64,r1 ; add #64,r2
    lit(0x79e)
    w += [0x430b, 0x2f36]                           # jsr @r3 ; push r3 (delay): 56 B
    w += [0x62f6, 0x63f6, 0x4f26, 0x000b, 0x0009]   # pop r2, r3 ; lds.l @r15+,pr ; rts ; nop
    if len(w) % 2:
        w.append(0x0009)
    pool = len(w)
    for k, (at, v) in enumerate(lits):
        slot = pool + 2 * k
        disp = (2 * slot - ((2 * at) & ~3) - 4) // 4
        assert 0 <= disp < 256
        w[at] |= disp
        w += [v >> 16, v & 0xffff]
    return w


def copy68():
    w = [0x2f16, 0x2f26]                          # mov.l r1,@-r15 ; mov.l r2,@-r15
    left = 34                                     # 語
    while left:
        n = min(16, left)
        for d in range(n):
            w += [0x6025, 0x8110 | d]             # mov.w @r2+,r0 ; mov.w r0,@(2d,r1)
        left -= n
        if left:
            w.append(0x7120)                      # add #32,r1
    return w + [0x62f6, 0x000b, 0x61f6]           # mov.l @r15+,r2 ; rts ; mov.l @r15+,r1


# 248 B の作業域 (0x1004b78 = voice + 12) を内蔵 ROM のボイスのコードがどう使うか (tools/firmware/sc8850_workarea.py で
# 網羅の仕事と ROM の 42 曲を見た、local/analysis/workarea.json): long 0-33 と 56-60 を読み、long 0-5、8-15、
# 18-26、30-32、36、37、40、41、44、45、48、49、52、53、56-59 を書く。long 34、35、38、39、42、43、46、47、50、51、
# 54、55、61 は一度も触らない (128 から先の 16 B のレコードの後半)。なので写し込みには読む long が、
# 写し出しには書く long が要る (読むだけの long を写し戻しても自分の値を運ぶだけで害はなく、連なりが長いままになる)。
COPY248_IN = [(0, 64), (64, 64), (128, 8), (224, 20)]                   # (バイトのずれ, 長さ): long 0-33、56-60
COPY248_OUT = [(0, 64), (64, 64), (128, 4), (144, 8), (160, 8), (176, 8), (192, 8), (208, 8), (224, 16)]
COPY248_UNTOUCHED = [34, 35, 38, 39, 42, 43, 46, 47, 50, 51, 54, 55, 61]  # 写し込まない long: 見張り (canary) はここに置く
WORK248 = 0x1004b78


def copy248_partial(org):
    """copy248_rom で、内蔵 ROM が読む long だけを写し込み (r1 = 作業域)、書く long だけを
    写し出す: 各向き 62 個でなく 40 個と 47 個。約束は同じ (r0、r1 は壊す、r2、r3 は保つ)。"""
    from sc8850_modedisp import Asm
    a = Asm(org)
    a.w += [0x4f22, 0x2f36, 0x2f26]                 # sts.l pr,@-r15 ; push r3, r2
    a.lit(0, WORK248)
    a.w += [0x3100]                                 # cmp/eq r0,r1
    a.br(0x8b, 'out')

    def segs(plan):
        at = 0
        for off, n in plan:
            d = off - at
            while d > 0:
                k = min(d, 127)
                a.w += [0x7100 | k, 0x7200 | k]     # add #k,r1 ; add #k,r2
                d -= k
            at = off
            a.lit(3, 0x796 + (64 - n) // 4 * 4)     # n バイト用の ROM の展開した入口 (0x796 = 64 B、long 1 個に 2 語)
            a.w += [0x430b, 0x2f36]                 # jsr @r3 ; push r3 (遅延スロット: 入口は rts ; pop r3 で終わる)
        a.w += [0x62f6, 0x63f6, 0x4f26, 0x000b, 0x0009]   # pop r2, r3 ; lds.l @r15+,pr ; rts ; nop

    segs(COPY248_IN)
    a.label('out')
    segs(COPY248_OUT)
    return a.finish()


# 0x21f588 は 1 巡に 256 枠を見る。空の枠 (状態のバイト +2 = 0) では割り込みを止め、
# バイトを読み、止めを解く。バイトの読みに止めは要らないので、ループの頭はまずそれを読み、0 ならすぐ
# ループの次へ (0x21f62a) 行く。そうでなければつなぎ (stub) が元の頭 (止め、読み直し) を動かし、前と同じく
# r0 = 状態で 0x21f5b6 へ戻る。R3 は頭の後のどの経路でも読み直される。
SLOT_HEAD = 0x21f5a4


def slot_head():
    """0x21f5a4-0x21f5b5 の代わりの 9 語。"""
    w = [0x84e2, 0x2008,                       # mov.b @(2,r14),r0 ; tst r0,r0
         0x8900 | ((0x21f62a - (SLOT_HEAD + 4 + 4)) // 2),   # bt 0x21f62a (at 0x21f5a8)
         0xd301, 0x432b, 0x0009,               # mov.l @(lit),r3 ; jmp @r3 ; nop
         SLOT_STUB >> 16, SLOT_STUB & 0xffff, 0x0009]        # 0x21f5b0 のリテラル (4 バイト境界) ; 予備
    return w


def slot_stub():
    """元の頭 (0x21f5a4-0x21f5b5) をフラッシュから動かし、0x21f5b6 へ戻る (状態 0 なら 0x21f60e)。"""
    w = [0x9300,                               # mov.w @(lit16),r3 = 0xff0f
         0x0002, 0x2039, 0xcb70, 0x400e,       # stc sr,r0 ; and r3,r0 ; or #0x70,r0 ; ldc r0,sr
         0x84e2, 0x600c, 0x8800,               # mov.b @(2,r14),r0 ; extu.b r0,r0 ; cmp/eq #0,r0
         0x8b00,                               # bf +n -> to_b6
         0xd300, 0x432b, 0x0009,               # mov.l @(lit 0x21f60e),r3 ; jmp @r3 ; nop
         0xd300, 0x432b, 0x0009]               # to_b6: mov.l @(lit 0x21f5b6),r3 ; jmp @r3 ; nop
    w[8] |= (12 - (8 + 2))                     # bf の跳び先は 12 番目
    # リテラル・プール (4 バイト境界): 0xff0f の語、その後に 2 つの long
    while (len(w) * 2) % 4:
        w.append(0x0009)
    pool = len(w)
    w += [0xff0f, 0x0009, 0x0021, 0xf60e, 0x0021, 0xf5b6]
    w[0] |= (2 * pool - (0 + 4)) // 2          # mov.w disp (pc + 4 + 2d)
    for at, slot in ((9, pool + 2), (12, pool + 4)):
        w[at] |= (2 * slot - ((2 * at) & ~3) - 4) // 4
    return w


def image_patches():
    """[(program ROM offset, bytes)]"""
    out = []
    for at, words in ((COPY68, copy68_xtrct()), (COPY248R, copy248_rom()), (SLOT_STUB, slot_stub())):
        code = b''.join(x.to_bytes(2, 'big') for x in words)
        nxt = min([a for a in (COPY248R, SLOT_STUB, END) if a > at])
        assert at + len(code) <= nxt, hex(at)
        out.append((at - 0x200000, code))
    out.append((SLOT_HEAD - 0x200000, b''.join(x.to_bytes(2, 'big') for x in slot_head())))
    for lit, to in LITERALS.items():
        out.append((lit - 0x200000, to.to_bytes(4, 'big')))
    return out


def script_lines():
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches()]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
