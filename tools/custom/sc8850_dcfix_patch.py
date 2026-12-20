#!/usr/bin/env python3
"""バグ候補 #14 (エフェクトの無音時の DC) のファームの当て物: プログラムのフラッシュの空きに置く処理で、50 Hz の
エフェクトのタスクがコーラスの刻み 0x25c240 の代わりに呼ぶ。その刻みを呼んだ後、無音の期間 (空きのボイス RAM 0x10004ac == 128)
に 1 回、XP エフェクト DSP の 3 つのエフェクトの入力の DC ブロッカー (チップ 0 の枠 97 / 147、入力 95 / 145。チップ 1 の
枠 95、入力 93) を抜く: 漏れの係数 -1.0 (0x2000)、入力の係数 0 を約 0.2 ms、その後 0x3fe0 / 0x1ff0 に戻す。書くのは
ファーム自身の CRAM の書き手 0x27252a (r4 枠、r5 値、r6 チップの基点)。無音の最初の刻みと、その後 64 刻み (約 1.3 秒) ごと。
鳴り続けるコーラス / ディレイがまだ送り込んでいるリバーブの入力も、その余韻が消えた後にもう一度抜くため。刻みの数:
RAM のバイト 0x107fff0 (起動後は使われない)、ボイスが鳴っている間は 0。

    local/venv/bin/python tools/custom/sc8850_dcfix_patch.py patches      # (番地, バイト列) を出す
    local/venv/bin/python tools/custom/sc8850_dcfix_patch.py image OUT.bin [--version 113C --build 1 --when 2026-10-03T12:00:00]

像には改造のビルドの印も付ける: VERSION 画面に Version 113C (起動時に USB のサブ MCU が受け取る版の語 0x0113 は
変えない)、Build 0001、組んだ日時を出し、アップデーターの "Update complete!" も同じ日時を出す。
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401

ORG = 0x2a1000                 # フラッシュの空き (0x2a0ed0-0x2e0000 は消去済み)
HOOK_LITERAL = 0x26feb0        # 50 Hz のタスクの 'JSR 0x25c240' の定数 (ここだけで使う)
ORIG = 0x25c240
FREE_VOICES = 0x10004ac
FLAG = 0x107fff0
CRAM_WRITE = 0x27252a
CHIP0, CHIP1 = 0xa00000, 0xa80000
BLOCKERS = ((CHIP0, 95, 97), (CHIP0, 145, 147), (CHIP1, 93, 95))   # (チップ, 入力の枠, 漏れの枠)
LEAK, INPUT = 0x3fe0, 0x1ff0
DRAIN_LOOPS = 2000             # 28 MHz で約 0.2 ms (dt / bf で 1 周 2 命令)
# インサーションの EFX (LSP、MB87837) は、データの輪と遅延メモリーに、自前の DC や小さなリミットサイクルを持つことがある
# (例 GTR Multi 3: エミュで -712 LSB、実機で -1122 / -1266。フランジャー、ピッチ・シフター、揺らすディレイ)。
# 両方を消さないと終わらない。無音の刻みが RELOAD_TICKS (約 4.7 秒、ディレイの余韻が消えるまで) 続き、EFX の設定の手順が
# 休んでいれば (状態 RAM 0x1053c48 == 0)、同じタイプのまま状態 1 から始め直す: ファーム自身のタイプ変更の手順
# (表 0x226e20、この差し込みのすぐ後に 0x270144 が進める) が ERAM を消すプログラム 1 を読み込み、
# その後にプログラムとパラメーターをもう一度読み込む。プログラム 1 が走る間 (状態 4、約 4 刻み。輪は使わない)、
# 無音の刻みごとに輪 (LSP のホスト 0x00-0x7f) を 0 にする。書き方は 0x2711f8 のホストへの書き込みの手順
# (0x5c0003 のビット 0 が消えるのを待ち、割り込みを止め、データ 0x5c0004-2、番地 0x5c0001-0)。これで読み込み直した
# プログラムは空の輪と ERAM から始まる (片方ずつ消すのでは足りない: 古い輪が遅延メモリーをまた満たす)。手順が休みに戻ったとき
# にもう 1 回消す (POST_TICKS: 読み込み直しそのものの立ち上がりの揺れを残さない)。無音の期間に 1 回だけ
# (読み込み直しはエフェクトを少し揺らすので、繰り返すと毎回新しい小さな DC が残る)。XP の抜き取りは 64 刻み以内に
# 続く。数: RAM のバイト FLAG + 1、255 で止まる。
LSP = 0x5c0000
EFX_STATE = 0x1053c48
ERAM_CLEAR_STATE = 4
RELOAD_TICKS = 236             # 符号を広げたバイトとして比べる (-20, -2)
POST_TICKS = 254


class Asm:
    """この処理に要る SH-2 の命令だけ。PC 相対の定数は定数プールに置く。"""
    def __init__(self, org):
        self.org, self.code, self.fix, self.labels, self.lits = org, [], [], {}, []

    def pc(self):
        return self.org + 2 * len(self.code)

    def w(self, v):
        self.code.append(v & 0xffff)

    def label(self, n):
        self.labels[n] = self.pc()

    def movl(self, value, rn):          # mov.l @(disp,PC),Rn
        self.fix.append(('l', len(self.code), value))
        self.w(0xd000 | rn << 8)

    def movw(self, value, rn):          # mov.w @(disp,PC),Rn (符号を広げる)
        self.fix.append(('w', len(self.code), value))
        self.w(0x9000 | rn << 8)

    def br(self, op, target):           # bf / bt / bra でラベルへ
        self.fix.append((op, len(self.code), target))
        self.w({'bf': 0x8b00, 'bt': 0x8900, 'bra': 0xa000}[op])

    def finish(self):
        # コードの後ろに定数プール、ロングは揃える
        pool, wpool = {}, {}
        for kind, _, v in self.fix:
            if kind == 'l':
                pool.setdefault(v, None)
            elif kind == 'w':
                wpool.setdefault(v, None)
        if len(self.code) % 2:
            self.w(0x0009)
        base = self.pc()
        for i, v in enumerate(pool):
            pool[v] = base + 4 * i
        wbase = base + 4 * len(pool)
        for i, v in enumerate(wpool):
            wpool[v] = wbase + 2 * i
        for kind, idx, v in self.fix:
            ipc = self.org + 2 * idx
            if kind == 'l':
                disp = (pool[v] - ((ipc + 4) & ~3)) // 4
                assert 0 <= disp < 256
                self.code[idx] |= disp
            elif kind == 'w':
                disp = (wpool[v] - (ipc + 4)) // 2
                assert 0 <= disp < 256
                self.code[idx] |= disp
            else:
                disp = (self.labels[v] - (ipc + 4)) // 2
                if kind == 'bra':
                    assert -2048 <= disp < 2048
                    self.code[idx] |= disp & 0xfff
                else:
                    assert -128 <= disp < 128
                    self.code[idx] |= disp & 0xff
        out = b''.join(struct.pack('>H', x) for x in self.code)
        out += b''.join(struct.pack('>I', v) for v in pool)
        out += b''.join(struct.pack('>H', v & 0xffff) for v in wpool)
        return out


def routine(xp_drain=True):
    a = Asm(ORG)
    a.w(0x4f22)                         # sts.l pr,@-r15
    a.w(0x2fe6)                         # mov.l r14,@-r15
    a.w(0x2fd6)                         # mov.l r13,@-r15
    a.movl(ORIG, 0)
    a.w(0x400b)                         # jsr @r0
    a.w(0x0009)                         # nop
    a.movl(FREE_VOICES, 1)
    a.w(0x6011)                         # mov.w @r1,r0
    a.movw(128, 2)
    a.w(0x3020)                         # cmp/eq r2,r0
    a.movl(FLAG, 14)
    a.br('bf', 'busy')
    a.w(0x84e1)                         # mov.b @(1,r14),r0 (EFX のやり直しのための無音の刻み、255 = -1 で止まる)
    a.w(0x88ff)                         # cmp/eq #-1,r0
    a.br('bt', 'counted')
    a.w(0x7001)                         # add #1,r0
    a.w(0x80e1)                         # mov.b r0,@(1,r14)
    a.w(0x84e1)                         # mov.b @(1,r14),r0 (符号を広げる)
    a.label('counted')
    a.movl(EFX_STATE, 5)
    a.w(0x8800 | (RELOAD_TICKS - 256) & 0xff)   # cmp/eq #-20,r0
    a.br('bf', 'noreload')
    a.w(0x6352)                         # mov.l @r5,r3 (EFX の設定の手順の状態)
    a.w(0x2338)                         # tst r3,r3
    a.br('bf', 'xp')                    # 手が空いていない (タイプの変更中か EFX がオフ): 今はしない
    a.w(0xe301)                         # mov #1,r3
    a.w(0x2532)                         # mov.l r3,@r5 (やり直し: ERAM を消し、プログラムとパラメーターをもう一度)
    a.br('bra', 'xp')
    a.w(0x0009)
    a.label('noreload')
    a.w(0x6303)                         # mov r0,r3 (刻み)
    a.w(0x6052)                         # mov.l @r5,r0
    a.w(0x8800 | ERAM_CLEAR_STATE)      # cmp/eq #4,r0 (プログラム 1 が ERAM を消している)
    a.br('bt', 'ring')
    a.w(0x2008)                         # tst r0,r0 (手順は休んでいるか)
    a.br('bf', 'xp')
    a.w(0x6033)                         # mov r3,r0
    a.w(0x8800 | (POST_TICKS - 256) & 0xff)   # cmp/eq #-2,r0
    a.br('bf', 'xp')
    a.label('ring')
    a.movl(LSP, 4)
    a.w(0xe100)                         # mov #0,r1 (輪の番地)
    a.label('lsp')
    a.w(0x8443)                         # mov.b @(3,r4),r0 (ホストのつなぎ口が使用中か)
    a.w(0xc801)                         # tst #1,r0
    a.br('bf', 'lsp')
    a.w(0x0302)                         # stc sr,r3
    a.w(0x6033)                         # mov r3,r0
    a.w(0xcbf0)                         # or #0xf0,r0 (割り込みを止める)
    a.w(0x400e)                         # ldc r0,sr
    a.w(0xe000)                         # mov #0,r0
    a.w(0x8044)                         # mov.b r0,@(4,r4) データのビット 23-16
    a.w(0x8043)                         # mov.b r0,@(3,r4) データのビット 15-8
    a.w(0x8042)                         # mov.b r0,@(2,r4) データのビット 7-0
    a.w(0x8041)                         # mov.b r0,@(1,r4) 番地のビット 8
    a.w(0x2410)                         # mov.b r1,@r4 番地のビット 7-0 (書き込みが始まる)
    a.w(0x430e)                         # ldc r3,sr
    a.w(0x7101)                         # add #1,r1
    a.w(0x6013)                         # mov r1,r0
    a.w(0xc880)                         # tst #0x80,r0
    a.br('bt', 'lsp')
    a.label('xp')
    if not xp_drain:                    # XP のブロッカーは DSP のプログラムで直してある (xp_microcode)
        a.br('bra', 'done')
        a.w(0x0009)
    a.w(0x60e0)                         # mov.b @r14,r0 (この無音の期間で前に抜いてからの刻み)
    a.w(0x7001)                         # add #1,r0
    a.w(0xc93f)                         # and #63,r0
    a.w(0x2e00)                         # mov.b r0,@r14
    a.w(0x8801)                         # cmp/eq #1,r0 (無音の最初の刻みと、その後 64 刻みごとに抜く)
    a.br('bf', 'done')
    a.movl(CRAM_WRITE, 13)

    def write(chip, slot, value):
        a.movw(slot, 4)
        if value == 0:
            a.w(0xe500)                 # mov #0,r5
        else:
            a.movw(value, 5)
        a.movl(chip, 6)
        a.w(0x4d0b)                     # jsr @r13
        a.w(0x0009)
    for chip, inp, leak in BLOCKERS:
        write(chip, leak, 0x2000)
        write(chip, inp, 0)
    a.movw(DRAIN_LOOPS, 1)
    a.label('wait')
    a.w(0x4110)                         # dt r1
    a.br('bf', 'wait')
    for chip, inp, leak in BLOCKERS:
        write(chip, inp, INPUT)
        write(chip, leak, LEAK)
    a.br('bra', 'done')
    a.w(0x0009)
    a.label('busy')
    a.w(0xe000)                         # mov #0,r0
    a.w(0x2e00)                         # mov.b r0,@r14
    a.w(0x80e1)                         # mov.b r0,@(1,r14)
    a.label('done')
    a.w(0x6df6)                         # mov.l @r15+,r13
    a.w(0x6ef6)                         # mov.l @r15+,r14
    a.w(0x4f26)                         # lds.l @r15+,pr
    a.w(0x000b)                         # rts
    a.w(0x0009)
    return a.finish()


# --- 改造のビルドの印 ----------------------------------------------------------------------------
# VERSION 画面 (テスト・モード / [F3][PART<][DEC]) は、Version と Build を書式の処理 0x29ae00 で 4 桁で出す (4 ビットごとに
# + '0' なので英字は出ない。ビルドの番号は 16 進の桁で出るので、画面には自前の読み出しから 16 ビットの BCD で渡す: 0000-9999)。組んだ日時は
# 0x220d50 の表の文字列。版の語 0x0113 そのものは起動時に USB のサブ MCU にも渡る (手合わせ 0x27607a、
# その 0xFB / 0xFC の求めに答える) ので変えない。画面の呼び出しだけを新しい読み出しに向ける。
FORMATTER = 0x29ae00           # FMT_ORG への跳びに替える (呼び手: VERSION 画面の 6 つの BSR)
FMT_ORG = 0x2a1200
VER_ORG = 0x2a1240
VERSION_SCREEN_LITERAL = 0x29ae78   # VERSION 画面の 'JSR 0x220d3a' の定数 (版の読み出し)
BUILD_SCREEN_LITERAL = 0x29ae7c     # 同じく 'JSR 0x220d40' の定数 (ビルドの読み出し。呼ぶのはこの画面だけ)
BLD_ORG = 0x2a1260
BUILD_INSN = 0x220d42          # ビルドの読み出しの遅延スロットにある 'MOV #41,R0' (Build 0029)
DATE_STR, TIME_STR = 0x22077c, 0x220787          # "11/28/2000", "14:31:49"
TAIL_DATE = 0x2fffee           # "11/28/00" + "14:57:18": アップデーターの "Update complete! Date / Time"


def formatter():
    """r5 の 16 進 4 桁を r4[0..3] へ、上の桁から。A-F は英字で。"""
    a = Asm(FMT_ORG)
    a.w(0xe704)                         # mov #4,r7
    a.w(0x7403)                         # add #3,r4
    a.label('loop')
    a.w(0xe20f)                         # mov #15,r2
    a.w(0x2259)                         # and r5,r2
    a.w(0xe309)                         # mov #9,r3
    a.w(0x3237)                         # cmp/gt r3,r2
    a.br('bf', 'digit')
    a.w(0x7207)                         # add #7,r2 ('A' - '9' - 1)
    a.label('digit')
    a.w(0x7230)                         # add #48,r2
    a.w(0x2420)                         # mov.b r2,@r4
    a.w(0x74ff)                         # add #-1,r4
    for _ in range(4):
        a.w(0x4521)                     # shar r5
    a.w(0x4710)                         # dt r7
    a.br('bf', 'loop')
    a.w(0x000b)                         # rts
    a.w(0x0009)
    return a.finish()


def version_accessor(value):
    a = Asm(VER_ORG)
    a.movw(value, 0)
    a.w(0x000b)                         # rts
    a.w(0x0009)
    return a.finish()


def marking(version=0x113C, build=1, when=None):
    import datetime
    when = when or datetime.datetime.now()
    assert 0 <= build <= 9999
    bcd = int(str(build), 16)               # 画面は 16 ビットの値を 16 進の桁で出すので、BCD にすると 10 進の数が出る (0026)
    jump = struct.pack('>HHHH', 0xd001, 0x402b, 0x0009, 0x0009) + struct.pack('>I', FMT_ORG)   # mov.l @(4,pc),r0; jmp @r0; nop; nop; .long
    return [(FMT_ORG, formatter()), (VER_ORG, version_accessor(version)),
            (FORMATTER, jump), (VERSION_SCREEN_LITERAL, struct.pack('>I', VER_ORG)),
            (BLD_ORG, version_accessor(bcd)), (BUILD_SCREEN_LITERAL, struct.pack('>I', BLD_ORG)),
            (DATE_STR, when.strftime('%m/%d/%Y').encode()), (TIME_STR, when.strftime('%H:%M:%S').encode()),
            (TAIL_DATE, when.strftime('%m/%d/%y%H:%M:%S').encode())]


# --- XP のエフェクトの入力の DC ブロッカーを元で直す ----------------------------------------------
# ブロッカーはそれぞれ状態 S を持つ (出力は A = S + 0.998 x、S += trunc(-A / 256))。XP の掛け算は 0 の方へ切り捨てるので、
# 入力がないと S は -255..255 のどこかで止まり、A もそこに留まる: これが無音時の DC。
# ファームが書き直さないプログラムの枠に置いた数命令で、毎サンプル S を 0 の方へ 1 つ動かす:
# S = max(S, min(S + 2, 1)) - 1 (0 より上なら S - 1、下なら S + 1、0 は 0 のまま)。これで S は必ずちょうど 0 に
# 届き、不感帯の外の S なら 1 サンプルに 1 LSB 漏れが増えるだけ。掛け算は出さない
# (後の枠が読む掛け算器と帰還のラッチはそのまま)。
# DSP のプログラムはリセットのたびに下の起動の表から読み込まれる (PRAM u32 x 288、その後に CRAM u16 x 288)。
# その場所の枠、セル、アキュムレーターの状態は、リバーブ / コーラス / ディレイのすべてのマクロで確かめた
# (道具: dumpxpdsp、0xa00000-0xb00000 に XPTRACE_WRITEPC)。
XP_TABLES = {0: (0x226280, 0x226700), 1: (0x225bc0, 0x226040)}
XP_NUDGES = (   # (チップ, 最初の枠, 状態のセル, アキュムレーターを控えるセルか None, 出力のセル, 出力を拾う枠, パラメーターの読み込みの移し先)
    # 第 79 回: 押し (nudge) は状態 S でなく、ブロッカーの出力 A = S + 0.998 x を 0 へ寄せる (S -= clamp(A, -1, 1)):
    # EFX (LSP) は送りの語 (i3[19]、例 -256) に一定の DC を持ち続けるので、状態を押すと漏れとつり合う所で落ち着き、
    # 最大約 255 LSB がディレイ / コーラスのループへ通る (リバーブの #37 の再来)。A はブロッカーの
    # 'acc = S + 0.998 x' の枠の直後にアキュムレーターにあり、そこで IRAM3 の空きのセルに控える。
    (0, 131, 0x08, None, 0x1c, 147, None),   # Chorus の入力のブロッカー (枠 145-149)。枠 131-138 は空きで、アキュムレーターは使われていない
    (0, 247, 0x11, 0x01, 0x1d, 97, 96),      # Delay の入力のブロッカー (95-99)。プログラムの最後の枠 246 の後、256 以内。
    # 枠 97 の書き込みの欄には、パラメーターのセル i3[3a] の読み込みがあった (パラメーターのラッチを立てるだけで、最初に読むのは
    # 枠 102): その読み込みを枠 96 へ移し (書き込みの欄が空き、96-97 にパラメーターのラッチを読むものはない)、97 で A を控える。
    # チップ 1 のリバーブの入力のブロッカー: xp1_input_nudge (第 78-79 回)
)

# --- XP1 の出力のつなぎ目: エフェクトの和に、チャンネルごとに DC ブロッカーを 1 つ ------------------------
# XP1 (DAC のチップ) は各出力のチャンネルを次のように作る: EFX の戻り (XP0 の SDIA の語 2 / 4、枠 190 / 210) と
# 自前のドライのミックスを 2 段の 1 次の区間 (191-199 / 211-219) に通し、+ コーラス / ディレイ (SDIA の語 3 /
# 5) + 2 つ目のドライのミックス + リバーブの出力 (IRAM3 09 / 0a、枠 202 / 222)、その後に x マスター (204 / 224)。
# すべてのエフェクトの無音時の DC (65 タイプすべての EFX、リバーブ、コーラス、ディレイ) がこの和 A に入る。つなぎ目は
# チャンネルごとに状態 S を持ってリバーブの出力のセルに足し (A への 1 倍の経路。このセルはほかでは読まれない)、
# A から更新する: S += trunc(-A / 8192) - clamp(A, -1, 1)。不感帯のない約 0.6 Hz のハイパスで、
# 入力がなければ A はちょうど 0 になる。A は 204 / 224 で控え (メモリーの欄が空いている枠)、
# S は次のサンプルでリバーブのセルに足す (184-187 / 207-210。210 の読み込みを 209 へ移して 210 で書けるようにする)。
# 更新はアキュムレーターが使われていない所で走らせる (236-241 / 244-250)。セル 0b-0e はチップ 1 では使われていない。
J_SL, J_SR, J_AL, J_AR = 0x0b, 0x0c, 0x0d, 0x0e
J_LEAK = 0x3fff                # -1/8192: ~0.6 Hz


# --- #37 (第 78-79 回): チップ 1 のリバーブの入力のブロッカーにも、その出力に押しを入れる ----------------------
# 下のつなぎ目は、リバーブの入力のブロッカーの張り付いた DC を出力で取り除くが、DC はなおリバーブの帰還のループを回り、
# その切り捨ての掛け算で、自分で続く +-1..4 LSB の模様になる (#37、実機の残り: Hall 2 の余韻の後にブロッカーの状態 i3[05] が
# 37 に留まり、そこに 0 を書けば残りは二度と出ない)。状態 S を 0 へ押す (コーラス / ディレイのブロッカーと同じ、Build 0035)
# だけでは、一定の DC が入り続けるとき (EFX のリバーブへの送り、例 3 Tap Delay) に足りない: S は押しと漏れがつり合う所で
# 落ち着き、約 200 LSB が通る。そこで押しはブロッカーの出力 A = S + 0.998 x に効かせる:
# 毎サンプル S -= clamp(A, -1, 1)。どんな一定の入力でも A はちょうど 0 で終わる (入力がなければ A = S、これまでと同じ)。
# A は枠 98 (書き込みの欄が空き) でアキュムレーターにあり、そこで IRAM3 のセル A_CELL に控える。
# 6 つの枠: チップ 1 にはアキュムレーターが使われていない 6 枠の並びがないので、枠 0-3 (proc[3e] / proc[3f] を
# mix[08] / mix[09] へ写す) を 1-4 へ移し (4 は空き)、枠 0 は io の事象を残して書き込みを受け持ち、251-255 (空き、
# プログラムの最後の枠 250 の後、走る 256 の内) が残りをする: アキュムレーターは 250 から枠 1 まで使われず、
# これらの枠はどれも掛け算を出さない。
XP1_NUDGE_CELL, XP1_A_CELL, XP1_A_SLOT = 0x05, 0x1e, 98


def xp1_input_nudge(P, C):
    """P, C: チップ 1 の起動時の PRAM / CRAM の並び (その場で書き換える)。"""
    assert P[4] & 0x0fffffff == 0 and C[4] == 0
    for sl in range(251, 256):
        assert P[sl] & 0x0fffffff == 0 and C[sl] == 0, sl
    assert (P[XP1_A_SLOT] >> 14) & 3 == 0, '枠 98 の書き込みの欄が使われている'
    io0 = P[0] & 0x0e000000
    assert all(P[sl] & 0x0fff0000 == 0 for sl in range(1, 4)) and P[0] & 0x01ff0000 == 0   # 引き継ぐ io / ERAM のビットはない
    for sl in (4, 3, 2, 1):
        P[sl], C[sl] = (P[sl - 1] & 0x0000ffff) | (P[sl] & 0xf0000000), C[sl - 1]
    P[XP1_A_SLOT] |= (3 << 14) | ((0xc0 | XP1_A_CELL) << 6)            # A_CELL <- A (そこでのアキュムレーター)
    body = [xp_slot(1, XP1_A_CELL),                                     # A を読む
            xp_slot(op=0x30, cram=0x0004),                              # acc = A        (並列の演算: 掛け算なし)
            (xp_slot(1, XP1_NUDGE_CELL)[0] | 0x0e, 1),                  # acc = min(acc, 1); S を読む
            xp_slot(op=0x1e, cram=0x7fff),                              # acc = max(acc, -1)
            xp_slot(op=0x30, cram=0x0007)]                              # acc = S - clamp(A)
    for k, (w, c) in enumerate(body):
        P[251 + k], C[251 + k] = (P[251 + k] & 0xf0000000) | w, c
    w, c = xp_slot(3, XP1_NUDGE_CELL)                                   # S <- acc (次のサンプルの枠 0)
    P[0], C[0] = (P[0] & 0xf0000000) | io0 | w, c


def xp1_junction(P, C):
    """P, C: チップ 1 の起動時の PRAM / CRAM の並び (その場で書き換える)。"""
    def put(slot, store=None, cell=None, op=None, cram=None, mem=None):
        w = P[slot]
        if store is not None:
            m = (0xc0 | cell) if cell is not None else mem
            w = (w & ~(0xff << 6) & ~(3 << 14)) | (store << 14) | (m << 6)
        if op is not None:
            w = (w & ~0x3f) | op
        P[slot] = w
        if cram is not None:
            C[slot] = cram & 0xffff
    for sl in range(185, 190):
        assert P[sl] & 0x0fffffff == 0
    P[184] &= 0x0e000000                      # io の事象は残す
    for sl in (207, 208, 209, 236, 237, 238, 239, 246, 247, 248, 249, 250):
        assert P[sl] & 0x0fffffff == 0 and C[sl] == 0, sl
    # 左: 184-187 で足し込み、204 で A、244 / 246-250 で更新
    put(184, 1, 0x09)                         # i3[09] を読む (リバーブ L)
    put(185, 1, J_SL, op=0x30, cram=0x0004)   # S_L を読む; acc = iram
    put(186, op=0x30, cram=0x0002)            # acc += iram (S_L)
    put(187, 3, 0x09)                         # i3[09] <- acc
    put(204, 3, J_AL)                         # A_L <- acc (マスターの前の和)
    put(244, 1, J_AL)                         # A_L を読む (245 までラッチに残る)
    put(246, 1, J_SL, op=0x24, cram=J_LEAK)   # S_L を読む; acc = A_L; mul <- A_L * -1/8192
    put(247, op=0x0e, cram=1)                 # acc = min(acc, 1)
    put(248, op=0x1e, cram=0x7fff)            # acc = max(acc, -1)
    put(249, op=0x30, cram=0x000c)            # acc = S + trunc(-A/1024) - clamp(A)
    put(250, 3, J_SL)                         # S_L <- acc
    # 右: 207-210 で足し込み、224 で A、234 / 236-241 で更新
    mem210 = (P[210] >> 6) & 0xff             # proc[34]、211 の掛け算が読む
    put(207, 1, 0x0a)                         # i3[0a] を読む (リバーブ R)
    put(208, 1, J_SR, op=0x30, cram=0x0004)   # S_R を読む; acc = iram
    put(209, 1, mem=mem210, op=0x30, cram=0x0002)   # proc[34] を読む (210 から移した); acc += iram (S_R)
    put(210, 3, 0x0a)                         # i3[0a] <- acc (210 は自分の演算を残す)
    put(224, 3, J_AR)
    put(234, 1, J_AR)
    put(236, 1, J_SR, op=0x24, cram=J_LEAK)
    put(237, op=0x0e, cram=1)
    put(238, op=0x1e, cram=0x7fff)
    put(239, op=0x30, cram=0x000c)
    put(241, 3, J_SR)                         # S_R <- acc (241 は演算と io の事象を残す)


def xp_slot(store=0, cell=0, op=0, cram=0):
    """XP DSP の枠 1 つの (io / ERAM のビットを除いた PRAM の語, CRAM)。cell = IRAM3 の番号。"""
    return (store << 14) | ((0xc0 | cell) << 6 if store else 0) | op, cram & 0xffff


def xp_nudge(cell, save=None, a_cell=None):
    load, put = (lambda c: xp_slot(1, c)), (lambda c: xp_slot(3, c))
    if a_cell is None:                         # S = max(S, min(S + 2, 1)) - 1 (状態を 0 へ)
        body = [load(cell),
                xp_slot(op=0x1f, cram=2),          # acc = iram + 2
                xp_slot(op=0x0e, cram=1),          # acc = min(acc, 1)
                xp_slot(op=0x30, cram=0x000b),     # acc = max(acc, iram)   (並列の演算、掛け算なし)
                xp_slot(op=0x0f, cram=0x7fff),     # acc = acc - 1
                put(cell)]
    else:                                      # S -= clamp(A, -1, 1) (出力を 0 へ)
        body = [load(a_cell),
                xp_slot(op=0x30, cram=0x0004),                  # acc = A        (並列の演算: 掛け算なし)
                (xp_slot(1, cell)[0] | 0x0e, 1),                # acc = min(acc, 1); S を読む
                xp_slot(op=0x1e, cram=0x7fff),                  # acc = max(acc, -1)
                xp_slot(op=0x30, cram=0x0007),                  # acc = S - clamp(A)
                put(cell)]
    if save is not None:                       # 次のサンプルの枠 0 がアキュムレーターを読む
        body = [put(save)] + body + [load(save), xp_slot(op=0x30, cram=0x0004)]   # acc = iram
    return body


def xp_microcode(rom, junction=True):
    out = []
    if junction:
        pram, cram = XP_TABLES[1]
        po, co = pram - 0x200000, cram - 0x200000
        P = list(struct.unpack('>288I', rom[po:po + 1152]))
        C = list(struct.unpack('>288H', rom[co:co + 576]))
        P0, C0 = list(P), list(C)
        xp1_junction(P, C)
        xp1_input_nudge(P, C)
        for sl in range(288):
            if P[sl] != P0[sl]:
                out.append((pram + 4 * sl, struct.pack('>I', P[sl])))
            if C[sl] != C0[sl]:
                out.append((cram + 2 * sl, struct.pack('>H', C[sl])))
    for chip, first, cell, save, a_cell, cap, moved in XP_NUDGES:
        pram, cram = XP_TABLES[chip]
        rd = lambda sl: struct.unpack('>I', rom[pram - 0x200000 + 4 * sl:pram - 0x200000 + 4 * sl + 4])[0]
        if moved is not None:                  # 拾う枠自身の読み込みを 1 枠前へ移す
            w_cap, w_mov = rd(cap), rd(moved)
            assert (w_mov >> 14) & 3 == 0 and (w_cap >> 14) & 3 == 1, (chip, moved, cap)
            out.append((pram + 4 * moved, struct.pack('>I', w_mov | (w_cap & 0x3fc0) | (1 << 14))))
            w_cap &= ~0xffc0
        else:
            w_cap = rd(cap)
            assert (w_cap >> 14) & 3 == 0, (chip, cap)
        out.append((pram + 4 * cap, struct.pack('>I', w_cap | (3 << 14) | ((0xc0 | a_cell) << 6))))   # A_CELL <- A
        for k, (word, coef) in enumerate(xp_nudge(cell, save, a_cell)):
            slot = first + k
            assert slot < 256
            po, co = pram - 0x200000 + 4 * slot, cram - 0x200000 + 2 * slot
            old = struct.unpack('>I', rom[po:po + 4])[0]
            assert old & 0x0001ffff == 0 and struct.unpack('>H', rom[co:co + 2])[0] == 0, (chip, slot)
            out.append((pram + 4 * slot, struct.pack('>I', (old & 0x0fff0000) | word)))   # io / ERAM のビットは残す
            out.append((cram + 2 * slot, struct.pack('>H', coef)))
    return out


# --- 入力の DC ブロッカーを直した EFX (LSP) のプログラム (tools/custom/lsp_blockfix.py) ----------------
# 読み込み 0x271088 はプログラム n を目次 0x22f448 (u16 の語の位置、u16 の語の数。語は 0x22f55c から) から取る。
# 直したプログラムは長くなるので、一式をフラッシュの空きに組み直し、読み込みの 2 つの定数
# (0x27114c 目次、0x271150 基点。ほかのコードは参照しない) をそこへ向ける。
LSP_INDEX, LSP_BASE, LSP_COUNT = 0x22f448, 0x22f55c, 69
NEW_INDEX, NEW_BASE = 0x2a1d00, 0x2a2000
LOADER_INDEX_LIT, LOADER_BASE_LIT = 0x27114c, 0x271150


def lsp_relocate(rom, fixed):
    """fixed: ROM のものに替える {プログラムの番号: [24 ビットの語]}。[(番地, バイト列)] を返す。"""
    index, blob = b'', b''
    for n in range(LSP_COUNT):
        o = LSP_INDEX - 0x200000 + 4 * n
        off, cnt = struct.unpack('>HH', rom[o:o + 4])
        words = fixed.get(n)
        data = b''.join(struct.pack('>I', w & 0xffffff) for w in words) if words is not None else \
            rom[LSP_BASE - 0x200000 + 4 * off:LSP_BASE - 0x200000 + 4 * (off + cnt)]
        index += struct.pack('>HH', len(blob) // 4, len(data) // 4)
        blob += data
    assert len(blob) // 4 < 0x10000 and NEW_BASE + len(blob) < 0x2e0000 and NEW_INDEX + len(index) <= NEW_BASE
    return [(NEW_INDEX, index), (NEW_BASE, blob),
            (LOADER_INDEX_LIT, struct.pack('>I', NEW_INDEX)), (LOADER_BASE_LIT, struct.pack('>I', NEW_BASE))]


LSP_VALIDATION = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'local', 'builds', 'lsp_validation.json')


# 第 82 回: XP の入力がブロッカーの出力を 0 へ寄せるようになった後 (Build 0036) でも、直しが無音に測れる違いを生む
# プログラムだけ (tools/bughunt/sc8850_efx_silence.py で 4 つの刺激 x 65 タイプ、その後に実機で直しありとなしを録った、
# local/hwtest/build37/): Rotary (9) と Tremolo Chorus (13) は直しがあるときだけデジタルの無音で終わる
# (実機でも)。Chorus//Delay (39) は実機で直しありが 4/4、なしが 3/4 (エミュは 4/4 と 2/4)。
# Dist-Delay (32) は実機で違いがなく (どちらも 4/4)、OD / OD2 (42) は直すと悪くなった (2/4 と 4/4) ので、
# 直せるほかの 35 のプログラムと同じく純正のまま (Distortion 4 と Rotary Multi 62 も直すと悪くなった)。
# プログラム 1 つが EFX のタイプ 1 つに当たる。
# 第 84 回: Tremolo (52) と Auto Pan (53) は、ブロッカーの直しを直して戻す (2 つのブロッカーが同じ入口の語を取り、
# 片方の跳びがもう片方を消していた。今は 1 つのブロックにまとめた): 4 つの刺激すべてで和音の後にデジタルの無音 (エミュ)。
LSP_KEEP = (9, 13, 39, 52, 53)
# 第 85 回: 道具が最後のブロッカーに届かないプログラム向けの、手で作った直し (tools/custom/lsp_blockfix.py の HAND)
LSP_HAND = (4, 20, 21, 25, 26, 27, 28, 29, 30, 31, 32, 36, 42, 43, 49, 55, 57, 60, 61, 62, 63)


def lsp_fixed_programs():
    """tools/custom/lsp_blockfix.py が入力の DC ブロッカーを直す EFX のプログラム (LSP_KEEP) の {プログラムの番号: 語}。"""
    import json
    import lsp_blockfix as B
    valid = json.load(open(LSP_VALIDATION))
    out = {}
    for n, _, w in B.programs():
        if n not in LSP_KEEP:
            continue
        v = valid.get(str(n), {})
        if not v.get('keep_fix', False):
            continue                       # tools/dsp/lsp_validate.py: 直すと無音時の出力が動いてしまう
        new, used, _ = B.patch3(w, B.protected(n), limit=v.get('limit'))
        if new is not None and used:
            out[n] = new
    for n, _, w in B.programs():
        if n in LSP_HAND:
            out[n] = B.HAND[n](w)
    return out


def patches(mark=None, xp_root=True, rom=None, routine_on=True, lsp=False):
    out = [(ORG, routine(xp_drain=not xp_root)), (HOOK_LITERAL, struct.pack('>I', ORG))] if routine_on else []
    if xp_root:
        out += xp_microcode(rom)
    if lsp:
        out += lsp_relocate(rom, lsp_fixed_programs())
    if mark is not None:
        out += mark
    return out


def image(src, dst, mark=None, xp_root=True, routine_on=True, lsp=False):
    d = bytearray(open(src, 'rb').read())
    for addr, b in patches(mark, xp_root, bytes(d), routine_on, lsp):
        o = addr - 0x200000
        if addr in (ORG, FMT_ORG, VER_ORG, NEW_INDEX, NEW_BASE):
            assert all(x == 0xff for x in d[o:o + len(b)])
        d[o:o + len(b)] = b
    # アップデーターの像のチェックサム: 最後の語を除く全語の 16 ビットの和 == 最後の語
    s = sum(struct.unpack('>%dH' % (len(d) // 2 - 1), bytes(d[:-2]))) & 0xffff
    d[-2:] = struct.pack('>H', s)
    open(dst, 'wb').write(d)


def main():
    import argparse
    import datetime
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd', choices=('patches', 'image'))
    ap.add_argument('out', nargs='?')
    ap.add_argument('--version', default='113C', help='VERSION 画面に出す (16 進 4 桁)')
    ap.add_argument('--build', type=int, default=1)
    ap.add_argument('--when', help='組んだ日時、YYYY-MM-DDTHH:MM:SS (既定は今)')
    ap.add_argument('--no-mark', action='store_true')
    ap.add_argument('--xp-drain', action='store_true', help='Build 0002 の方式: DSP のプログラムを直す代わりに、無音のときに XP のブロッカーを抜く')
    ap.add_argument('--no-routine', action='store_true', help='SH の無音時の処理 (LSP の読み込み直し) を入れない')
    ap.add_argument('--lsp', action='store_true', help='入力の DC ブロッカーを直した EFX のプログラム (置き直した一式)')
    a = ap.parse_args()
    when = datetime.datetime.fromisoformat(a.when) if a.when else datetime.datetime.now().replace(microsecond=0)
    mark = None if a.no_mark else marking(int(a.version, 16), a.build, when)
    if a.cmd == 'patches':
        import paths
        for addr, b in patches(mark, not a.xp_drain, open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()):
            print(f'{addr:06x} {len(b):4d} B  {b.hex(" ")}')
    else:
        import paths
        image(os.path.join(paths.ROMS, 'sc8850_program.bin'), a.out, mark, not a.xp_drain, not a.no_routine, a.lsp)


if __name__ == '__main__':
    main()
