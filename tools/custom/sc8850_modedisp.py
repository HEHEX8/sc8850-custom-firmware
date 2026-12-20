#!/usr/bin/env python3
"""今のシステムのモード (GS / GM1 / GM2 / XG) を SC-8850 の演奏の画面に出す。

ファームは GS / GM1 / GM2 のモードの変数を持たず、パートを初期化し直すだけ。モードは 2 つの事実から分かる:
  - XG: 旗の語 RAM 0x1052ca0 (隠れた XG のモードで 1。XG System On で立ち、Roland の SysEx ならどれでも消える)
  - それ以外は、パート 1 のバイト +0x429 (パートの構造は *(0x1052850)、各 0x450)。書くのはシステムの
    リセットだけ: GS リセット / 電源投入 (0x205f02) で 0x48、GM1 System On (0x21cdc2) で 0、GM2 System On
    (0x21ceb6) で 0x7f。パラメーターの SysEx、コントローラー、パネルの編集はどれも触らない (網羅の仕事 + デモ曲)。

文字は演奏の画面を描くときだけ書き、20 Hz の書き直しでは書かない: 画面の係 0x28cb00 は
メッセージ 1 で全てを描き (リテラル 0x28cbc0 を通して 0x293540 を呼ぶ)、メッセージ 3 で描き直す。その
最後の段 0x28cdac はまず画面を消し (0x2730d8)、その後に F キーのタブを描き、0x294110 で終わる
(リテラル 0x28cee8)。どちらのリテラルもつなぎ (stub) へ行き、つなぎは元を呼んでからモードを描く。モードが変わる
だけでは画面は描き直されないので、20 Hz の書き直し (0x28cc1c を通る 0x293cd2) もモードの手順を呼ぶ。
そのときはモードを前に描いたもの (RAM の 1 バイト) と比べるだけで、変わったら描く。
モードの手順は、ファームの小さなフォントの手順 0x273c74 (列、ドットの行、
文字) で 3 文字を左上、パート / バンクの行と楽器のアイコンの間に書く: 演奏の画面のどの状態でも
空いていた帯 (16 パート全てのレベル・メーター、ピークの印、43 の楽器のアイコンと名前、ドラム・パート、
パート A-D、ミュート / ソロ)。

    local/venv/bin/python tools/custom/sc8850_modedisp.py > patch.txt     (xptrace progpatch lines)
"""
BASE = 0x200000
STUB_DRAW_ALL = 0x2b5100        # メッセージ 1 (演奏の画面を描く)
STUB_REDRAW = 0x2b5140          # メッセージ 3 (描き直し)、タブの描画 0x28cdac の後
STUB_REFRESH = 0x2b5180         # メッセージ 11 (20 Hz の書き直し): モードが変わったときだけ描く
MODE_ROUTINE = 0x2b5200
ROUTINE_TARGET = None           # 踏み台が呼ぶ先。None なら MODE_ROUTINE (第 117 回: mapcap の modedraw が、上限のとき反転して描く)
STRINGS = 0x2b52c0
HOOKS = [(0x28cbc0, 0x293540, STUB_DRAW_ALL, 1), (0x28cee8, 0x294110, STUB_REDRAW, 1),   # (リテラル, 元, つなぎ, 強制)
         (0x28cc1c, 0x293cd2, STUB_REFRESH, 0)]
STATE = 0x105ee9c               # 前に描いたモード (その文字列の番地の下位バイト)。DEBUG MAIN の "Try Count" で、書くのは
                                # 電源投入時の RAM の消しだけ、読むのはその隠れた画面だけ (0x2986dc)
DRAW_CHAR = 0x273c74            # 小さなフォント (5 x 6)、フレーム・バッファー 0x10549f0 へ 1 文字 (1 ドット行 27 B)
LCD_DIRTY = 0x105eeec           # 液晶の更新が要るとき、描画の手順 (0x273b48) が 1 を置く
XG_FLAG = 0x1052ca0
PART_BASE_PTR, MODE_BYTE = 0x1052850, 0x429
TEXT = ['GS ', 'GM1', 'GM2', 'XG ']
X0, Y0 = 0, 11                  # 列 0 (x 0-17)、ドット行 11-17: 演奏の画面のどの状態でも空き


class Asm:
    def __init__(self, org):
        self.org, self.w, self.lits, self.fix, self.labels = org, [], [], [], {}

    def lit(self, reg, v):
        self.lits.append((len(self.w), v))
        self.w.append(0xd000 | (reg << 8))

    def br(self, op, label):
        self.fix.append((len(self.w), op, label))
        self.w.append(0)

    def label(self, name):
        self.labels[name] = len(self.w)

    def finish(self):
        for at, op, lab in self.fix:
            d = self.labels[lab] - (at + 2)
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


def hook_stub(org, original, force):
    """元を呼び (R4-R7 の引数は触らない)、その後にモードの手順を呼ぶ (R4 = 強制)。元の
    R0 を返す。"""
    a = Asm(org)
    a.w += [0x4f22, 0x2fe6]                 # sts.l pr,@-r15 ; push r14
    a.lit(1, original)
    a.w += [0x410b, 0x0009, 0x6e03]         # jsr @r1 ; nop ; mov r0,r14
    a.lit(1, ROUTINE_TARGET or MODE_ROUTINE)
    a.w += [0x410b, 0xe400 | force, 0x60e3]  # jsr @r1 ; mov #force,r4 ; mov r14,r0
    a.w += [0x6ef6, 0x4f26, 0x000b, 0x0009]  # pop r14 ; lds.l @r15+,pr ; rts ; nop
    return a.finish()


def mode_routine(x0=X0, y0=Y0):
    a = Asm(MODE_ROUTINE)
    a.w += [0x4f22, 0x2fe6, 0x2fd6]         # sts.l pr,@-r15 ; push r14, r13
    a.lit(0, XG_FLAG)
    a.w += [0x6001, 0x2008]                 # mov.w @r0,r0 ; tst r0,r0
    a.lit(14, STRINGS + 12)                 # "XG "
    a.br(0x8b, 'draw')                      # bf draw
    a.lit(0, PART_BASE_PTR)
    a.w += [0x6002]                         # mov.l @r0,r0
    a.lit(1, MODE_BYTE)
    a.w += [0x001c, 0x600c]                 # mov.b @(r0,r1),r0 ; extu.b r0,r0
    a.lit(14, STRINGS + 4)                  # "GM1"
    a.w += [0x8800]                         # cmp/eq #0,r0
    a.br(0x89, 'draw')
    a.lit(14, STRINGS + 8)                  # "GM2"
    a.w += [0x887f]                         # cmp/eq #127,r0
    a.br(0x89, 'draw')
    a.lit(14, STRINGS)                      # "GS "
    a.label('draw')
    # 強制 (R4 != 0) でなければ、モードが前に描いたものと違うときだけ描く
    a.lit(1, STATE)
    a.w += [0x60e3, 0x600c, 0x2448]         # mov r14,r0 ; extu.b r0,r0 ; tst r4,r4
    a.br(0x8b, 'paint')                     # bf paint (強制)
    a.w += [0x6210, 0x622c, 0x3020]         # mov.b @r1,r2 ; extu.b r2,r2 ; cmp/eq r2,r0
    a.br(0x89, 'out')                       # bt out (変わらない)
    a.label('paint')
    a.w += [0x2100]                         # mov.b r0,@r1 (覚える)
    a.w += [0xe000 | (13 << 8) | (x0 & 0xff)]   # mov #col0,r13
    for _ in range(3):
        a.w += [0x64d3, 0xe500 | (y0 & 0xff), 0x66e4]   # mov r13,r4 ; mov #y0,r5 ; mov.b @r14+,r6
        a.lit(0, DRAW_CHAR)
        a.w += [0x400b, 0x7d01]             # jsr @r0 ; add #1,r13
    a.lit(1, LCD_DIRTY)
    a.w += [0xe001, 0x2101]                 # mov #1,r0 ; mov.w r0,@r1
    a.label('out')
    a.w += [0x6df6, 0x6ef6, 0x4f26, 0x000b, 0x0009]   # pop r13, r14 ; lds.l @r15+,pr ; rts ; nop
    return a.finish()


def image_patches():
    out = []
    for lit, orig, stub, force in HOOKS:
        code = hook_stub(stub, orig, force)
        assert len(code) <= 0x40
        out.append((stub - BASE, code))
        out.append((lit - BASE, stub.to_bytes(4, 'big')))
    code = mode_routine()
    assert MODE_ROUTINE + len(code) <= STRINGS
    out.append((MODE_ROUTINE - BASE, code))
    out.append((STRINGS - BASE, b''.join(t.encode() + b'\0' for t in TEXT)))
    return out


def script_lines():
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches()]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
