#!/usr/bin/env python3
"""GS リセットの処理を速くする (第 96 回、Build 0067)。

GS リセット (40 00 7F) の処理は ASGN タスクが CPU を約 55 ms 占有する (エミュ、実機は約 63.5 ms: 8850SEQ の waitbench)。
その間に届いたメッセージは受信キューで待つので、シーケンサーはリセットの後 70 ms 空けている。内訳 (エミュの標本化):
  - 内蔵 ROM のバイト・コピー 0x840 が約 25 ms (1 バイトずつ写す汎用 memcpy)
  - 0x21f384 (パート構造の 0x270-0x398 を 0 にする、64 パート x 2 回) が約 10 ms。うち 128 B は 1 バイトずつのループ

改造:
  1. FCOPY: 0x840 と同じ呼び方 (r0 = バイト数、r1 = 写し先、r2 = 写し元。r2-r4 は保つ、r0 は写した最後のバイト) の速いコピー。
     両端の 4 バイト境界の揃い方が同じなら、頭のバイトを写してから ROM の長語コピー 0x780 (64 B 以下は展開ループ) で写し、
     残りのバイトを写す。2 バイトずれていれば長語で読んで語 2 つで書く。奇数のずれなら 0x840 をそのまま呼ぶ。GS リセットで呼ばれるフラッシュ側の 4 つのプール語を FCOPY に向ける
     (どの呼び出しも、戻った後に r0 / r1 を読み直すか、そのまま戻るだけ)。
  2. 内蔵 ROM 0x7abc (ドラム・セットの楽器ごとに 110 B のレコードをフラッシュからパートの RAM へ写す、4 ドラム・パート x 128 鍵で約 10 ms)
     をフラッシュに複製し、0x840 の定数を FCOPY に替える。外の関数への BSR (0x879e、0x87cc、0x8582、0x7c92) は複製の後ろの踏み台
     (mov.l @(定数),r0 ; jmp @r0) へ向ける。どの行き先も r0 を書く前に読まない (C の関数で r0 は引数ではない)。
     呼び出し元のプール語 0x20a31c を複製に向ける。
  3. 内蔵 ROM 0xb6fe (パートごとに DRAM 0x1000b78 + パート番号 x 128 の 128 B を 0xff で埋める。1 バイトごとに番地を計算し直し、
     64 パートで約 5 ms) の代わりに、長語 32 回で埋める FILL。出口のレジスター (r0 = 埋めた先頭、r1 = r5 = 128、r6 = -1、
     r7 = 0x1000b78) も ROM と同じにする。GS リセットの道のプール語 0x206028 だけを向ける。
  4. 0x21f384 をその場で書き直す: 同じ番地 (区間の外は触らない) を、後ろから mov.l / mov.w / mov.b r0,@-r1 で 0 にする。
     構造体の先頭は 4 バイト境界 (0x103b674 から 1104 B 間隔、エミュで確認)。

    local/venv/bin/python tools/custom/sc8850_resetfast.py > patch.txt      (xptrace の progpatch 行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sc8850_servram as SR  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2db000, 0x2db600            # 空きフラッシュ (bugfix2 0x2da000-、usbflash 0x2dc000- の間)
FILL = 0x2db0f8                            # 0xb6fe の代わり (FCOPY の後ろ)
CLONE = 0x2db140                           # 0x7abc の複製 (FCOPY の後ろ)
DRUM_BLOCK = (0x7abc, 0x7c92, [(0x7abc, 0x7b9e), (0x7bb8, 0x7c92)])   # 0x7b9e-0x7bb8 は途中の定数プール
DRUM_COPY_LIT = 0x7cf0                     # 0x7abc が読む 0x840 の定数 (ブロックの外のプール)
DRUM_CALLER = 0x20a31c                     # 0x7abc を指すフラッシュのプール語
FILL_ROM, FILL_POOL, FILL_BASE = 0xb6fe, 0x206028, 0x1000b78   # 0xff で埋める ROM の関数、それを指すプール語 (0x205df0)、埋める表
BYTECOPY, LONGCOPY = 0x840, 0x780          # 内蔵 ROM のバイト・コピーと長語コピー
# GS リセットの道で 0x840 を指すプール語 (呼び出し元の関数): 0x20464c、0x2048ee ほか、0x20652c、0x21fae0
COPY_POOLS = (0x204710, 0x2049d8, 0x206728, 0x21fb10)
CLEAR_FN, CLEAR_END = 0x21f384, 0x21f4e0   # 0 クリアの関数 (rts の遅延スロットまで) と、その後ろのプール
CLEAR_CALLERS = (0x2080e0, 0x20a64c)       # この関数を指すプール語 (書き直しても番地は変わらない)
# 0x21f384 が 0 にする区間 (構造体の先頭からのオフセット、[始め, 終わり))。区間の間のすき間は書かない
CLEAR_SPANS = [(0x270, 0x286), (0x288, 0x29e), (0x2a0, 0x2b6), (0x2b8, 0x338), (0x338, 0x34e), (0x350, 0x356),
               (0x368, 0x369), (0x36a, 0x380), (0x382, 0x398)]


class Asm:
    """小さなアセンブラー: 条件分岐 (8 ビット) と bra (12 ビット) のラベル、mov.l の定数プール。"""
    def __init__(self, org):
        self.org, self.w, self.lits, self.fix, self.labels = org, [], [], [], {}

    def lit(self, reg, v):
        self.lits.append((len(self.w), v))
        self.w.append(0xd000 | (reg << 8))

    def br(self, op, label):                # op: 0x89 bt / 0x8b bf / 0x8d bt/s / 0x8f bf/s / 0xa bra
        self.fix.append((len(self.w), op, label))
        self.w.append(0)

    def label(self, name):
        self.labels[name] = len(self.w)

    def finish(self):
        for at, op, lab in self.fix:
            d = self.labels[lab] - (at + 2)
            if op == 0xa:
                assert -2048 <= d < 2048
                self.w[at] = 0xa000 | (d & 0xfff)
            else:
                assert -128 <= d < 128
                self.w[at] = (op << 8) | (d & 0xff)
        while (self.org + 2 * len(self.w)) % 4:
            self.w.append(0x0009)
        pool = len(self.w)
        for k, (at, v) in enumerate(self.lits):
            slot = pool + 2 * k
            disp = (self.org + 2 * slot - ((self.org + 2 * at) & ~3) - 4) // 4
            assert 0 <= disp < 256, disp
            self.w[at] |= disp
            self.w += [v >> 16, v & 0xffff]
        return b''.join(x.to_bytes(2, 'big') for x in self.w)


def fcopy():
    """0x840 の代わり。r0 = n、r1 = 写し先、r2 = 写し元。r2-r5 と pr を保ち、r0 = 写した最後のバイト (n = 0 なら 0)。"""
    a = Asm(ORG)
    a.w += [0x2f26, 0x2f36, 0x2f46, 0x2f56, 0x4f22]   # r2, r3, r4, r5, pr を積む
    a.w += [0x6403, 0x2448]                 # mov r0,r4 (残り) ; tst r4,r4
    a.br(0x89, 'out')                       # n = 0: r0 = 0 のまま戻る
    a.w += [0x6313, 0x232a, 0xe503, 0x2358]  # mov r1,r3 ; xor r2,r3 ; mov #3,r5 ; tst r5,r3
    a.br(0x89, 'head')                      # 揃い方が同じなら速い道
    a.w += [0xe501, 0x2358]                 # mov #1,r5 ; tst r5,r3
    a.br(0x89, 'whead')                     # 2 バイトずれ: 長語で読んで語 2 つで書く
    a.lit(3, BYTECOPY)                      # 奇数のずれ: 純正のバイト・コピー (r0-r2 はそのまま)
    a.w += [0x430b, 0x0009]                 # jsr @r3 ; nop
    a.br(0xa, 'out')
    a.w += [0x0009]
    a.label('whead')                        # 写し元が 4 バイト境界に来るまで 1 バイトずつ (写し先は 2 バイト境界になる)
    a.w += [0x6023, 0xc803]                 # mov r2,r0 ; tst #3,r0
    a.br(0x89, 'wmid')
    a.w += [0x2448]                         # tst r4,r4
    a.br(0x89, 'done')
    a.w += [0x6024, 0x2100, 0x7101]         # mov.b @r2+,r0 ; mov.b r0,@r1 ; add #1,r1
    a.br(0xa, 'whead')
    a.w += [0x74ff]                         # add #-1,r4
    a.label('wmid')                         # 16 B ずつ展開して (フラッシュの命令の取り出しが重いので) 写す
    a.w += [0x6543, 0x4509, 0x4509, 0x2558]  # mov r4,r5 ; shlr2 r5 ; shlr2 r5 ; tst r5,r5
    a.br(0x89, 'w4')
    a.label('w16')
    for k in range(4):                      # mov.l @r2+,r0 ; mov.w r0,@(4k+2,r1) ; shlr16 r0 ; mov.w r0,@(4k,r1)
        a.w += [0x6026, 0x8110 | (2 * k + 1), 0x4029, 0x8110 | (2 * k)]
    a.w += [0x4510]                         # dt r5
    a.br(0x8f, 'w16')                       # bf/s w16
    a.w += [0x7110]                         # add #16,r1
    a.w += [0xe00f, 0x2409]                 # mov #15,r0 ; and r0,r4
    a.label('w4')
    a.w += [0x6543, 0x4509, 0x2558]         # mov r4,r5 ; shlr2 r5 ; tst r5,r5
    a.br(0x89, 'tail')
    a.label('wloop')                        # 4 バイト: 上位の語を先頭へ、下位の語を +2 へ (ビッグ・エンディアン)
    a.w += [0x6026, 0x8111, 0x4029, 0x2101, 0x7104, 0x4510]   # mov.l @r2+,r0 ; mov.w r0,@(2,r1) ; shlr16 r0 ; mov.w r0,@r1 ; add #4,r1 ; dt r5
    a.br(0x8b, 'wloop')
    a.w += [0xe003, 0x2409]                 # mov #3,r0 ; and r0,r4
    a.br(0xa, 'tail')
    a.w += [0x0009]
    a.label('head')                         # 写し先が 4 バイト境界に来るまで 1 バイトずつ
    a.w += [0x6013, 0xc803]                 # mov r1,r0 ; tst #3,r0
    a.br(0x89, 'mid')
    a.w += [0x2448]                         # tst r4,r4
    a.br(0x89, 'done')
    a.w += [0x6024, 0x2100, 0x7101]         # mov.b @r2+,r0 ; mov.b r0,@r1 ; add #1,r1
    a.br(0xa, 'head')
    a.w += [0x74ff]                         # add #-1,r4
    a.label('mid')                          # 4 の倍数の分を ROM の長語コピー 0x780 で。64 B を超えると 0x780 は 1 ロングずつの
    a.lit(3, LONGCOPY)                      # ループ (0x820) になるので、64 B ずつ展開版の表引きで呼ぶ (r1、r2、r3 はそのまま)
    a.w += [0xe540]                         # mov #64,r5
    a.label('m64')
    a.w += [0x3453]                         # cmp/ge r5,r4
    a.br(0x8b, 'mrest')
    a.w += [0x430b, 0xe040]                 # jsr @r3 ; mov #64,r0
    a.w += [0x7140, 0x7240]                 # add #64,r1 ; add #64,r2
    a.br(0xa, 'm64')
    a.w += [0x74c0]                         # add #-64,r4
    a.label('mrest')
    a.w += [0xe0fc, 0x2049, 0x2008]         # mov #-4,r0 ; and r4,r0 ; tst r0,r0
    a.br(0x89, 'tail')
    a.w += [0x6503]                         # mov r0,r5
    a.w += [0x430b, 0x0009]                 # jsr @r3 ; nop (60 B 以下: 表引き)
    a.w += [0x315c, 0x325c, 0x3458]         # add r5,r1 ; add r5,r2 ; sub r5,r4
    a.label('tail')                         # 残りのバイト
    a.w += [0x2448]                         # tst r4,r4
    a.br(0x89, 'done')
    a.w += [0x6024, 0x2100, 0x7101]         # mov.b @r2+,r0 ; mov.b r0,@r1 ; add #1,r1
    a.br(0xa, 'tail')
    a.w += [0x74ff]                         # add #-1,r4
    a.label('done')                         # 0x840 と同じく r0 = 写した最後のバイト (符号拡張)
    a.w += [0x71ff, 0x6010, 0x7101]         # add #-1,r1 ; mov.b @r1,r0 ; add #1,r1
    a.label('out')
    a.w += [0x4f26, 0x65f6, 0x64f6, 0x63f6, 0x000b, 0x62f6]   # pr, r5, r4, r3 を戻す ; rts ; r2 を戻す
    return a.finish()


def fill():
    """0xb6fe の代わり (r4 = パート構造、+15 がパート番号)。表は 4 バイト境界なので長語で後ろから埋める。"""
    a = Asm(FILL)
    assert FILL_BASE % 4 == 0
    a.lit(7, FILL_BASE)
    a.w += [0x844f, 0x4008, 0x4008, 0x4008, 0x4000, 0x307c]   # mov.b @(15,r4),r0 ; r0 <<= 7 ; add r7,r0
    a.w += [0xe6ff, 0x6103, 0x7140, 0x7140, 0xe504]   # mov #-1,r6 ; mov r0,r1 ; add #64,r1 (x2) ; mov #4,r5
    a.label('loop')
    a.w += [0x2166] * 8                     # mov.l r6,@-r1 (x8)
    a.w += [0x4510]                         # dt r5
    a.br(0x8b, 'loop')
    a.w += [0xe140, 0x311c, 0x000b, 0x6513]  # mov #64,r1 ; add r1,r1 ; rts ; mov r1,r5
    return a.finish()


def irom():
    return open(os.path.join(paths.ROMS, 'sc8850_boot.bin'), 'rb').read()


def drum_clone(rom):
    """0x7abc の複製 + 踏み台。外への BSR はいったん nop にして SR.relocate で写し、あとで踏み台への BSR に書き戻す。"""
    start, end, code = DRUM_BLOCK
    rd = lambda a: int.from_bytes(rom[a:a + 2], 'big')
    rom2, far = bytearray(rom), {}
    for lo, hi in code:
        for a in range(lo, hi, 2):
            w = rd(a)
            if w >> 12 == 0xb:              # bsr
                t = a + 4 + 2 * SR.sext(w & 0xfff, 12)
                if not start <= t < end:
                    far[a] = t
                    rom2[a:a + 2] = b'\x00\x09'
    assert sorted(set(far.values())) == [0x7c92, 0x8582, 0x879e, 0x87cc], far
    body = SR.relocate(bytes(rom2), DRUM_BLOCK, CLONE, {DRUM_COPY_LIT: ORG}, base=0)
    w = [int.from_bytes(body[k:k + 2], 'big') for k in range(0, len(body), 2)]
    if (CLONE + 2 * len(w)) % 4:
        w.append(0x0009)
    tramp = {}
    for t in sorted(set(far.values())):     # 踏み台: mov.l @(+4),r0 ; jmp @r0 ; nop ; (詰め) ; 定数
        tramp[t] = CLONE + 2 * len(w)
        assert tramp[t] % 4 == 0
        w += [0xd001, 0x402b, 0x0009, 0x0009, t >> 16, t & 0xffff]
    for a, t in far.items():
        at = CLONE + (a - start)
        d = (tramp[t] - (at + 4)) // 2
        assert -2048 <= d < 2048
        w[(a - start) // 2] = 0xb000 | (d & 0xfff)
    return b''.join(x.to_bytes(2, 'big') for x in w)


def clear_routine():
    """0x21f384 の置き換え (r4 = パート構造の先頭、4 バイト境界)。後ろから @-r1 で 0 を書く。"""
    end = CLEAR_SPANS[-1][1]
    w = [0x9100, 0x314c, 0xe000]            # mov.w @(lit),r1 ; add r4,r1 ; mov #0,r0
    pos = end
    for lo, hi in reversed(CLEAR_SPANS):
        if pos != hi:                       # すき間を飛ばす
            d = hi - pos
            assert -128 <= d < 0
            w.append(0x7100 | (d & 0xff))   # add #d,r1
        pos = hi
        while pos > lo:
            if pos % 4 == 0 and pos - 4 >= lo:
                w.append(0x2106); pos -= 4  # mov.l r0,@-r1
            elif pos % 2 == 0 and pos - 2 >= lo:
                w.append(0x2105); pos -= 2  # mov.w r0,@-r1
            else:
                w.append(0x2104); pos -= 1  # mov.b r0,@-r1
    w += [0x000b, 0x0009]                   # rts ; nop
    lit_at = len(w)
    w.append(end)
    w[0] |= (2 * lit_at - 4) // 2           # mov.w @(disp,pc): 番地 = 命令 + 4 + 2 * disp
    assert 0 <= (2 * lit_at - 4) // 2 < 256
    return b''.join(x.to_bytes(2, 'big') for x in w)


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: int.from_bytes(img[a - BASE:a - BASE + n], 'big')
    for p in COPY_POOLS:
        assert rd(p, 4) == BYTECOPY, hex(p)
    for p in CLEAR_CALLERS:
        assert rd(p, 4) == CLEAR_FN, hex(p)
    assert rd(CLEAR_FN, 2) == 0x90ac and rd(CLEAR_END - 4, 2) == 0x000b    # mov.w @(0x21f4e0),r0 ... rts
    # 0x21f384 の途中を指すプール語が無いこと (偶数番地の 4 バイトを全部見る)
    for a in range(BASE, BASE + len(img) - 3, 2):
        v = rd(a, 4)
        assert not (CLEAR_FN < v < CLEAR_END), f'{a:x} -> {v:x}'
    rom = irom()
    assert int.from_bytes(rom[DRUM_COPY_LIT:DRUM_COPY_LIT + 4], 'big') == BYTECOPY
    assert rd(DRUM_CALLER, 4) == DRUM_BLOCK[0]
    assert rd(FILL_POOL, 4) == FILL_ROM and rom[FILL_ROM:FILL_ROM + 4] == bytes.fromhex('e500914f')
    fc, fl, dc, cl = fcopy(), fill(), drum_clone(rom), clear_routine()
    assert ORG + len(fc) <= FILL and FILL + len(fl) <= CLONE and CLONE + len(dc) <= LIMIT and CLEAR_FN + len(cl) <= CLEAR_END
    assert all(b == 0xff for b in img[ORG - BASE:LIMIT - BASE])
    out = [(ORG - BASE, fc), (FILL - BASE, fl), (CLONE - BASE, dc), (CLEAR_FN - BASE, cl),
           (DRUM_CALLER - BASE, CLONE.to_bytes(4, 'big')), (FILL_POOL - BASE, FILL.to_bytes(4, 'big'))]
    out += [(p - BASE, ORG.to_bytes(4, 'big')) for p in COPY_POOLS]
    return out


def script_lines(img=None):
    out = []
    for off, data in image_patches(img):
        for k in range(0, len(data), 64):
            out.append(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
    return out


if __name__ == '__main__':
    print('\n'.join(script_lines()))
