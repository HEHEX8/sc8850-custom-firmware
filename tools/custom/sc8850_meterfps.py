#!/usr/bin/env python3
"""レベル・メーターを 1 秒に 20 回でなく 40 回更新する (演奏の画面と ALL の画面)。

MAIN の周期のタイマー (内蔵 ROM の RTOS: イベント・フラグのオブジェクト 0xfffff220 がタイマーの節を兼ね、周期は +6) は
0x2ed0 で 50 ms に置かれる (MAIN の初期化、リテラル 0x2748cc。0x27495e で短い待ちの後に戻す、リテラル 0x274990)。刻みごとに
MAIN は 0x295238 (リテラル 0x2748dc) を呼び、それが今の画面にメッセージ 11 を送る (0x295aa8、画面の id
*(0x105fe72)、*(0x10602b6) のビット 0x80 で門を通す)。画面はメッセージ 11 の段で時間を数える: 演奏の画面は
メッセージごとに窓の時計から 50 ms を引く (0x293752(50))。なのでメッセージ 11 自体は 20 Hz のままでなければならない。

改造:
  - その 2 か所から 50 で呼ばれた 0x2ed0 は 25 を受ける (ほかの周期、例えば 100 ms の待ちはそのまま通す)。
  - 刻みの係はつなぎ (stub) を通り、本当の刻み (0x295238) は、内蔵 ROM のミリ秒の数 *(0xfffff004) で前の本当の刻みから
    45 ms 以上たったときだけ送る (状態: 前の本当の刻みの ms、語
    0x105ee94。電源投入時の設定だけが書き、隠れた画面だけが読む DEBUG MAIN の数。本当の刻みのたびにその時刻を
    置くので、MAIN が止まれば前と全く同じく刻みを失い、窓は純正の長さを保つ)。ほかの刻みではメーターだけを描き直す: 演奏の画面 (id 0x0d) か ALL の
    画面 (id 0x0e) で、システムの窓が数えていないとき (0x10602b4 のビット 0x1000。これがあると 0x295238 も
    メッセージ 11 を飛ばす。Build 0007 / 0008 はこの検査がなく、窓の上にメーターを描いた)、かつ 0x2938cc が画面の
    窓は出ていないと言うとき、画面のメーターの手順を呼ぶ (0x293cd2 を
    演奏の画面のリテラル 0x28cc1c を通して。なのでモードの表示の鉤 (hook) はその前に残る。ALL の画面では 0x287e24)。
  - ピークの印は書き直しの数で数える (10 回保ち、書き直しごとに 8 下がる): 20 回保ち 4 下がるにして時間を保つ。

    local/venv/bin/python tools/custom/sc8850_meterfps.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
PERIOD_STUB = 0x2b6400
TICK_STUB = 0x2b6440
SET_PERIOD = 0x2ed0
PERIOD_LITERALS = (0x2748cc, 0x274990)
TICK_LITERAL, ROM_TICK = 0x2748dc, 0x295238
PLAY_METER_LITERAL, ROM_PLAY_METER = 0x28cc1c, 0x293cd2
ALL_METER = 0x287e24
NO_POPUP = 0x2938cc
SCREEN_ID, TICK_GATE = 0x105fe72, 0x10602b6
POPUP_FLAGS = 0x10602b4           # ビット 0x1000: システムの窓 (0x2950aa) が数えている。そのとき 0x295238 はメッセージ 11 を飛ばす
PLAY_ID, ALL_ID = 0x0d, 0x0e
MS = 0xfffff004
STATE = 0x105ee94
HALF = 25
PEAKS = [(0x293d4c, 0xe30a, 0xe314), (0x293d7a, 0x73f8, 0x73fc),     # 演奏の画面: 保ち 10 -> 20、下がり 8 -> 4
         (0x287e8e, 0xe30a, 0xe314), (0x287ebc, 0x73f8, 0x73fc)]     # ALL の画面


def period_stub():
    a = Asm(PERIOD_STUB)
    a.w += [0x6043, 0x8832]                 # mov r4,r0 ; cmp/eq #50,r0
    a.br(0x8b, 'go')                        # bf go
    a.w += [0xe400 | HALF]                  # mov #25,r4
    a.label('go')
    a.lit(1, SET_PERIOD)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop
    return a.finish()


def tick_stub(play_meter):
    a = Asm(TICK_STUB)
    a.w += [0x4f22]                         # sts.l pr,@-r15
    a.lit(1, MS)
    a.w += [0x6112]                         # mov.l @r1,r1            ms
    a.lit(2, STATE)
    a.w += [0x6321, 0x633d,                 # mov.w @r2,r3 ; extu.w r3,r3   前の本当の刻み
            0x6013, 0x3038, 0x600d,         # mov r1,r0 ; sub r3,r0 ; extu.w r0,r0
            0xe42d, 0x3042]                 # mov #45,r4 ; cmp/hs r4,r0
    a.br(0x8b, 'half')                      # bf half
    a.w += [0x2211, 0x4f26]                 # mov.w r1,@r2 ; lds.l @r15+,pr   (前 + 50 でなく今: MAIN が止まれば
                                            #  純正のファームと同じく刻みを失い、窓の時間は変わらない)
    a.lit(0, ROM_TICK)
    a.w += [0x402b, 0x0009]                 # jmp @r0 ; nop               本当の刻み
    a.label('half')
    a.lit(1, TICK_GATE)
    a.w += [0x6011, 0xc880]                 # mov.w @r1,r0 ; tst #0x80,r0
    a.br(0x89, 'out')                       # bt out
    a.lit(1, POPUP_FLAGS)
    a.w += [0x6011, 0x4019, 0xc810]         # mov.w @r1,r0 ; shlr8 r0 ; tst #0x10,r0   (ビット 0x1000: 窓が出ている)
    a.br(0x8b, 'out')                       # bf out: 本当の刻みも画面に何も送らない
    a.lit(1, SCREEN_ID)
    a.w += [0x6011, 0x8800 | PLAY_ID]       # mov.w @r1,r0 ; cmp/eq #0x0d,r0
    a.br(0x89, 'play')                      # bt play
    a.w += [0x8800 | ALL_ID]                # cmp/eq #0x0e,r0
    a.br(0x8b, 'out')                       # bf out
    a.lit(1, NO_POPUP)
    a.w += [0x410b, 0x0009, 0x2008]         # jsr @r1 ; nop ; tst r0,r0
    a.br(0x89, 'out')                       # bt out
    a.lit(1, ALL_METER)
    a.w += [0x410b, 0x0009]                 # jsr @r1 ; nop
    a.br(0xa0, 'out')                       # bra out
    a.w += [0x0009]
    a.label('play')
    a.lit(1, NO_POPUP)
    a.w += [0x410b, 0x0009, 0x2008]         # jsr @r1 ; nop ; tst r0,r0
    a.br(0x89, 'out')                       # bt out
    a.lit(1, play_meter)
    a.w += [0x410b, 0x0009]                 # jsr @r1 ; nop
    a.label('out')
    a.w += [0x4f26, 0x000b, 0x0009]         # lds.l @r15+,pr ; rts ; nop
    return a.finish()


def image_patches(img=None):
    """img: 直しを当てるプログラムの像 (演奏の画面のメーターのリテラルは、もう鉤を指していることがある)。"""
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd32 = lambda a: int.from_bytes(img[a - BASE:a - BASE + 4], 'big')
    rd16 = lambda a: int.from_bytes(img[a - BASE:a - BASE + 2], 'big')
    play_meter = rd32(PLAY_METER_LITERAL)
    assert play_meter == ROM_PLAY_METER or 0x2b4000 <= play_meter < 0x2e0000, hex(play_meter)
    assert rd32(TICK_LITERAL) == ROM_TICK and all(rd32(x) == SET_PERIOD for x in PERIOD_LITERALS)
    ps, ts = period_stub(), tick_stub(play_meter)
    assert PERIOD_STUB + len(ps) <= TICK_STUB and TICK_STUB + len(ts) <= TICK_STUB + 0xc0
    out = [(PERIOD_STUB - BASE, ps), (TICK_STUB - BASE, ts), (TICK_LITERAL - BASE, TICK_STUB.to_bytes(4, 'big'))]
    out += [(x - BASE, PERIOD_STUB.to_bytes(4, 'big')) for x in PERIOD_LITERALS]
    for at, old, new in PEAKS:
        assert rd16(at) == old, hex(at)
        out.append((at - BASE, new.to_bytes(2, 'big')))
    return out


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
