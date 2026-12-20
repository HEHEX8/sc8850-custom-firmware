#!/usr/bin/env python3
"""確かめた SC-8850 のファームのバグの修正 (docs/不具合候補.md)。

#10  XG のドラムの音色選択 (0x2085de): バンク MSB 126 (XG の SFX キット) では、プログラム番号に上限なしで +120 するので、
     プログラム 8 以上はキットの表 (データ ROM 0x10a54e) の SFX の行を越えて GM2 の行を引く: パートは
     GM2 のドラムセットを鳴らし、128 以上のプログラムのバイトを持ち続け、表示の範囲の確かめがこれを内部の
     エラー "Parameter ID='00195' Is Over Range" として出す (実機で確かめた)。修正: 7 を超えるプログラムは 7 とみなす。7 の
     項目はプログラム 2-7 と同じく 0xff (キットなし) なので、既にあるコードがプログラムチェンジを無視する (前の
     バンク・プログラム・マップに戻す)。その場のコードには余地がない: 0x2085ec-0x2085f4 で、空いた
     16 ビットのプールの語 (0x208662、どの命令も読まない詰め物) から stub の番地を作って stub へ跳ぶ (跳びの遅延スロットは次の
     道の無害な "mov #120,r3")。
#4   EFX の Cutoff の値で 2.5kHz と 4kHz の間の "3.15Hz" (文字列 0x2850cc、Stereo Flanger、Stereo Chorus、Lo-Fi 2 が使う):
     " 3.15Hz" -> "3.15kHz" (同じ 8 バイト)。
#17  Use For Rhythm Part = OFF (40 1x 15 00) を書くと、値が変わらなくても、パートの Assign Mode (40 1x 14) を 1 に戻す
     (0x215346-0x21535c: +0x3a1 に and #0xfd、or #1)。だから送り返したバルクダンプ (アドレスの順で 14 のあと 15) では
     Assign Mode が戻らない。修正: その 2 つの操作をビットに触らないものにする (and #0xff、or #0)。ドラムの分岐
     (値 1、2) は、これまでどおり同じドラムマップのほかのパートの設定を取る (0x206770)。
#19  (当てない) Stereo-EQ の M1 / M2 の周波数の係数 (0x22c728) が切り捨てなので、315 Hz が 279 Hz で鳴る。その
     バイトだけを丸めても (PEQ_ROUNDED) エミュでは 298.5 Hz に動くだけ: 周波数 x Q と利得の記録のほかの
     係数は切り捨てた F に合わせて作ってあるので、本当の修正はそれらの記録も作り直す (実機の試験のあとで)。
#20  GS の Delay の時間を変える (40 01 52-54、時間の違う Delay マクロ) と、ディレイラインの作り直し (状態の表
     0x22202c) が走る。その段 3 (0x25c764) が XP チップ 0 の CRAM 0x97 (Chorus のフィードバックの係数) に 0 を書き、戻しの
     段はそれを書き戻さないので、Chorus Feedback が切れたままになる (実機ではまだ確かめていない)。修正: 作り直しの
     最後の状態 (6、0x25c9a0、ディレイのレベルを戻して 0 へ帰る) を stub へ入らせる。stub は CRAM 0x97 を
     Chorus の設定から書き直し (*0x1053424 の塊のバイト +2 を << 6。Chorus Feedback の処理 0x25c35e と同じ)、そのあと
     純正の状態 6 を走らせる。作り直しの間の消音はそのまま。
#26  CHANNEL MSG RX PORT (00 01 bb、塊 bb) はパートの Rx チャンネルのバイトを (old & 0x0F) + port x 16 に書き換える
     (0x20ed5a-0x20ed66)。そのため、Rx チャンネルが OFF (バイト 0x40) のパートが、ポートが変わらなくても、そのポートの
     チャンネル 1 でオンに戻る (実機ではまだ確かめていない)。修正はその場で (同じ 7 命令): アドレスは
     R1 (後で使わない) に作り、OFF のバイトは変えずに書き戻す:
       add r2,r1 ; mov.b @r1,r0 ; cmp/eq #64,r0 ; bt store ; and #15,r0 ; add r13,r0 ; store: mov.b r0,@r1
#25  FB P.Shifter (EFX 01 61): その LSP のプログラムの像は Hi Gain のシェルフの b1 を +0x088d で持つが、蓄えた既定の
     Hi Gain (58、-6 dB) なら -0x083c (0xf7c4、表 0x228f1a) になる。b0 と極は合う。タイプを選んでも像の
     語はそのままで、58 を送り直しても変わらないとして飛ばされるので、Hi Gain を変えるまで、エフェクトは 0 / -6 dB でなく
     低域 +1.8 dB / 高域 -7.8 dB で鳴る (実機ではまだ確かめていない)。修正: 像の cc のバイト 08 / 8d -> f7 / c4 を両方の
     チャンネルで。プログラムがどこにあっても当てる (DC 修正のビルドは置き場を移した写しを持つ)。

#31  XG の SysEx (第 66 回): XG の解釈は 1 バイトずつの状態機械 (0x21d608) で、各処理は次のバイトの処理を
     返す。作っていないアドレスを飛ばすときは、再開のアドレス・処理を 0x1052cae / 0x1052cb8 に書き、
     ROLAND のアドレスの進め役 (stepper) 0x20da4c を返す。ところがこれは GS の解釈の変数 (0x1052af8 / 0x1052b08 / 0x1052b0c)
     を読む: XG の再開の変数はどこも読まない。そのため (a) XG の複数バイトの書き込みで、作っていないバイトより後ろがすべて
     捨てられる (マルチパートのバルク: 0x12 Chorus Send から後ろすべて。エフェクトのバルク: Chorus Type とリターン)。
     (b) 捨てたバイトごとに GS の 16 ビットのアドレス 0x1052af8 が進む (作っていないアドレスの上位バイトへのメッセージの
     全バイトも: 01 Information、03-07 Insertion Effects、10+ A/D)。それが 0x0000 に一周すると (XG System On から
     そういうバイトが約 32,700) GS の再開 0x1052b08 (0) と等しくなり、解釈は GS の処理
     0x1052b0c (0) へ跳ぶ: PC = 0、例外の繰り返しで音源が止まる。修正: 空いたフラッシュに XG の進め役を置き (0x1052caa と
     0x1052cae を比べ、7 ビットの繰り上がり、再開のアドレスで 0x1052cb8 を末尾で呼ぶ)、XG のプールの語の 0x20da4c を置き換える。
     0x20da4c を指していたアドレスの上位の表の項目 (隙間) は、メッセージを無視させる (0x20d9f6)。じかに入る 2 つの
     飛ばし (0x21dd1a Dry Level / Variation Send、0x21dbd8 lo 29-2f) は再開のアドレスを part << 8 | lo でなく part << 4 | lo で
     作っていた (shll2 x 2 -> shll8)。Portamento Time の出口は再開なしで進め役を返していたので、先に
     再開を無効にする (0xffff) 入り口から進め役へ入らせる。
#32  XG の Drum Setup (3n rr pp): パラメーター pp >= 0x10 を無視するはずの確かめ (0x21dd48-0x21dd66) が
     (unsigned short)(addr << 16 | addr >> 16) = 0 を計算するので決して働かず、pp は 16 項目の処理の表を
     pp & 0xF で引く: EQ Bass Gain (20) が Pitch Coarse を、EQ Treble Gain (21) が Pitch Fine を、EQ Bass Freq (24) が Pan を、EQ Treble
     Freq (25) が Reverb Send を、HPF Cutoff (50) と Velocity Sense Pitch (60) が Pitch Coarse を、Velocity Sense LPF (61) が Pitch
     Fine を書き換える。セットアップ番号 n (addr の上位 & 0xF) も確かめないので、セットアップ 8-15 (38-3F) は 8 つのドラム
     セットアップ (0x104d79c + n x 0x50c) を越えて、タスクのスタック・リングバッファー・ボイスのバッファーを指す。修正: 確かめは
     本来のバイトの入れ替えを計算し (lo << 8 | note > 0x0f80 <=> pp >= 0x10)、セットアップのポインターの呼び出しは stub を通して、
     n >= 8 には使っていない RAM の塊 (0x1010000) を渡す。
#33  XG の Part Mode (08 nn 07): DRUMS1 (2) はドラムセットアップの番号 1、DRUMS2 (3) は 2、DRUMS3 / 4 (4 / 5) は 3 / 4 を取るが、
     Drum Setup の SysEx 30 / 31 / 32 / 33 は番号 0 / 1 / 2 / 3 を書き換える (既定のパート 10 は番号 0)。だから
     DRUMS1 にしたパートは Drum Setup 1 の書き換えをすべて無視し、代わりに Drum Setup 2 に従う (1 つずれ。エミュでボイスの
     音高で確かめた)。修正: 4 つの即値 'or #1..#4' -> 'or #0..#3' (DRUM (1) と DRUMS1 はどちらも番号 0)。

    local/venv/bin/python tools/custom/sc8850_bugfix.py > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sc8850_modedisp import Asm  # noqa: E402

BASE = 0x200000
XG_STUB = 0x2b6520
XG_HOOK, XG_POOL_WORD, XG_CONTINUE = 0x2085ec, 0x208662, 0x208604
OFF_PC = 0x39d
STR_315 = 0x2850cc
ASSIGN_AND, ASSIGN_OR = 0x21534c, 0x21535a
PEQ_FREQ = 0x22c728                 # 16 x (byte, flag)
PEQ_ROUNDED = {2: (7, 8), 4: (12, 13), 5: (15, 16), 10: (49, 50), 12: (77, 78), 13: (97, 98), 14: (120, 121)}
CHO_STUB = 0x2b7a00
RXPORT_AT = 0x20ed5a
RXPORT_OLD = bytes.fromhex('6313 6023 332c 001c c90f 30dc 2300'.replace(' ', ''))
RXPORT_NEW = bytes.fromhex('312c 6010 8840 8901 c90f 30dc 2100'.replace(' ', ''))
PSHIFT_HI = [(bytes.fromhex('0020620800c0508d'), bytes.fromhex('002062f700c050c4')),
             (bytes.fromhex('0020660800c0508d'), bytes.fromhex('002066f700c050c4'))]
DLY_STATES, DLY_LAST, DLY_LAST_FN = 0x22202c, 6, 0x25c9a0      # 作り直しは状態 1..6 を走り、0 に戻る
CHO_BLOCK, CRAM_WRITE, XP0, CRAM_CHO_FB = 0x1053424, 0x27252a, 0xa00000, 0x97

# XG (第 66 回): #31 進め役 (stepper)、#32 ドラムセットアップの確かめ、#33 パートのモード
XGSKIP_STUB = 0x2b7b00                                  # 空いたフラッシュ (0x2b7a00 の chorus-fb の stub は 0x40 B 未満。bootdiag の計測のビルドは 0x2b7a00- を使い回す)
XG_HI_TABLE, XG_HI_GAP, XG_IGNORE, GS_STEPPER = 0x201998, (1, 3, 5, 7), 0x20d9f6, 0x20da4c
XG_STEPPER_POOLS = (0x21ddb8, 0x21df14, 0x21e304, 0x21e424, 0x21ea60, 0x21ed40)
XG_STEPPER_POOL_NORESUME = 0x21ee60                    # Portamento Time の出口
XG_SHIFTS = ((0x21dd1a, 0x21dd22), (0x21dbda, 0x21dbde))  # shll2 r12 x 2 -> shll8 r12 ; nop
XG_DRUM_CHECK_AT, XG_DRUM_CHECK_OLD = 0x21dd48, bytes.fromhex('d51d 2f40 64e1 644d 922b 2549 4529 634d 4328 253b'.replace(' ', ''))
XG_DRUM_CHECK_NEW = bytes.fromhex('0009 2f40 64e1 644d 922b 6543 4518 6343 4319 253b'.replace(' ', ''))
XG_DRUM_PTR_POOL, XG_DRUM_SETUP_FN, XG_DRUM_DUMMY = 0x21ddcc, 0x204622, 0x1010000   # プールの語 '01000560' (0x204622 を指す RAM のポインター)
XG_PARTMODE = ((0x21e7b8, 0xcb01, 0xcb00), (0x21e712, 0xcb02, 0xcb01), (0x21e748, 0xcb03, 0xcb02), (0x21e77e, 0xcb04, 0xcb03))
XG_CAA, XG_CAE, XG_CB8 = 0x1052caa, 0x1052cae, 0x1052cb8


def xg_stepper_stubs():
    """Returns (code, noresume_entry, skip_entry, drum_entry, drum_ptr) laid out from XGSKIP_STUB."""
    a = Asm(XGSKIP_STUB)
    a.lit(1, XG_CAE)                        # noresume: cae = 0xffff にしてから skip へ
    a.w += [0xe0ff, 0x2101]                 # mov #-1,r0 ; mov.w r0,@r1
    a.label('skip')
    a.lit(1, XG_CAA)
    a.w += [0x6011, 0x600d]                 # mov.w @r1,r0 ; extu.w r0,r0          今のアドレス (mid << 8 | lo)
    a.lit(3, XG_CAE)
    a.w += [0x6231, 0x622d, 0x3020]         # mov.w @r3,r2 ; extu.w r2,r2 ; cmp/eq r2,r0
    a.br(0x8b, 'step')                      # bf step
    a.lit(3, XG_CB8)
    a.w += [0x6332, 0x432b, 0x0009]         # mov.l @r3,r3 ; jmp @r3 ; nop         再開の処理がこのバイトを取る
    a.label('step')
    a.w += [0x6203, 0xc97f, 0x887f]         # mov r0,r2 ; and #0x7f,r0 ; cmp/eq #0x7f,r0
    a.br(0x8b, 'inc1')                      # bf inc1
    a.w += [0x727f, 0x7201]                 # add #0x7f,r2 ; add #1,r2             lo 7f -> 次の mid (合わせて +0x81)
    a.label('inc1')
    a.w += [0x7201, 0x2121]                 # add #1,r2 ; mov.w r2,@r1
    skip_entry = XGSKIP_STUB + 2 * a.labels['skip']
    a.lit(0, skip_entry)
    a.w += [0x000b, 0x0009]                 # rts ; nop                            次のバイト: またこの進め役
    a.label('drum')
    a.w += [0xe107, 0x3416]                 # mov #7,r1 ; cmp/hi r1,r4             セットアップ番号 n > 7 ?
    a.br(0x89, 'dummy')                     # bt dummy
    a.lit(1, XG_DRUM_SETUP_FN)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop                        純正: セットアップの基点 + n x 0x50c
    a.label('dummy')
    a.lit(0, XG_DRUM_DUMMY)
    a.w += [0x000b, 0x0009]                 # rts ; nop                            使っていない RAM の塊が書き換えを受ける
    code = a.finish()
    drum_entry = XGSKIP_STUB + 2 * a.labels['drum']
    ptr = XGSKIP_STUB + len(code)           # RAM 0x1000560 の代わりに読ませる 4 バイトのポインターの語
    return code + drum_entry.to_bytes(4, 'big'), XGSKIP_STUB, skip_entry, drum_entry, ptr


def xg_patches(img):
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    code, noresume, skip, drum, ptr = xg_stepper_stubs()
    assert all(b == 0xff for b in rd(XGSKIP_STUB, len(code))) and len(code) <= 0x80
    out = [(XGSKIP_STUB - BASE, code)]
    for i in XG_HI_GAP:
        at = XG_HI_TABLE + 12 * i + 8
        assert rd(at, 4) == GS_STEPPER.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, XG_IGNORE.to_bytes(4, 'big')))
    for at in XG_STEPPER_POOLS + (XG_STEPPER_POOL_NORESUME,):
        assert rd(at, 4) == GS_STEPPER.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, (noresume if at == XG_STEPPER_POOL_NORESUME else skip).to_bytes(4, 'big')))
    for a1, a2 in XG_SHIFTS:
        assert rd(a1, 2) == b'\x4c\x08' and rd(a2, 2) == b'\x4c\x08', (hex(a1), hex(a2))
        out += [(a1 - BASE, b'\x4c\x18'), (a2 - BASE, b'\x00\x09')]
    assert rd(XG_DRUM_CHECK_AT, len(XG_DRUM_CHECK_OLD)) == XG_DRUM_CHECK_OLD, rd(XG_DRUM_CHECK_AT, 20).hex()
    out.append((XG_DRUM_CHECK_AT - BASE, XG_DRUM_CHECK_NEW))
    assert rd(XG_DRUM_PTR_POOL, 4) == (0x1000560).to_bytes(4, 'big')
    out.append((XG_DRUM_PTR_POOL - BASE, ptr.to_bytes(4, 'big')))
    for at, old, new in XG_PARTMODE:
        assert rd(at, 2) == old.to_bytes(2, 'big'), hex(at)
        out.append((at - BASE, new.to_bytes(2, 'big')))
    return out


def xg_stub():
    a = Asm(XG_STUB)
    a.lit(0, OFF_PC)
    a.w += [0x024c, 0x622c,                 # mov.b @(r0,r4),r2 ; extu.b r2,r2       プログラム
            0xe307, 0x3236]                 # mov #7,r3 ; cmp/hi r3,r2
    a.br(0x8b, 'ok')                        # bf ok
    a.w += [0x6233]                         # mov r3,r2                             7 を超えたら 7 (キットなし)
    a.label('ok')
    a.w += [0x7278, 0x0424]                 # add #120,r2 ; mov.b r2,@(r0,r4)
    a.lit(1, XG_CONTINUE)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop
    return a.finish()


def chorus_fb_stub():
    a = Asm(CHO_STUB)
    a.w += [0x4f22]                         # sts.l pr,@-r15
    a.lit(1, CHO_BLOCK)
    a.w += [0x6112, 0x8412, 0x650c,         # mov.l @r1,r1 ; mov.b @(2,r1),r0 ; extu.b r0,r5     Chorus Feedback
            0x4508, 0x4508, 0x4508]         # shll2 r5 x 3                                       << 6
    a.lit(4, CRAM_CHO_FB)
    a.lit(6, XP0)
    a.lit(1, CRAM_WRITE)
    a.w += [0x410b, 0x0009, 0x4f26]         # jsr @r1 ; nop ; lds.l @r15+,pr
    a.lit(1, DLY_LAST_FN)
    a.w += [0x412b, 0x0009]                 # jmp @r1 ; nop                                      純正の状態 6
    return a.finish()


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    assert rd(XG_HOOK, 10) == bytes.fromhex('9037024c7278a0070424'), rd(XG_HOOK, 10).hex()
    assert rd(XG_POOL_WORD, 2) == b'\xff\xff'
    assert rd(STR_315, 8) == b' 3.15Hz\x00'
    assert rd(ASSIGN_AND, 2) == b'\xc9\xfd' and rd(ASSIGN_OR, 2) == b'\xcb\x01'
    disp = (XG_POOL_WORD - (XG_HOOK + 4)) // 2
    assert 0 <= disp < 256 and XG_STUB >> 16 == 0x2b and (XG_STUB & 0xffff) < 0x8000
    hook = [0x9100 | disp,                  # mov.w @(pool),r1     (= stub & 0xffff)
            0xe32b, 0x4328, 0x313c,         # mov #0x2b,r3 ; shll16 r3 ; add r3,r1
            0x412b]                         # jmp @r1  (遅延スロット: 次の道の mov #120,r3)
    stub = xg_stub()
    assert XG_STUB + len(stub) <= XG_STUB + 0x40
    for k, (old, new) in PEQ_ROUNDED.items():
        assert rd(PEQ_FREQ + 2 * k, 2) == bytes([old, 0]), (k, rd(PEQ_FREQ + 2 * k, 2).hex())
    assert rd(DLY_STATES + DLY_LAST * 4, 4) == DLY_LAST_FN.to_bytes(4, 'big')
    pshift = []
    for old, new in PSHIFT_HI:
        i = img.find(old)
        assert i >= 0, old.hex()
        while i >= 0:
            pshift.append((i, new))
            i = img.find(old, i + 1)
    assert rd(RXPORT_AT, len(RXPORT_OLD)) == RXPORT_OLD, rd(RXPORT_AT, 14).hex()
    cho = chorus_fb_stub()
    assert all(b == 0xff for b in rd(CHO_STUB, len(cho)))
    return [(XG_STUB - BASE, stub), (XG_POOL_WORD - BASE, (XG_STUB & 0xffff).to_bytes(2, 'big')),
            (XG_HOOK - BASE, b''.join(x.to_bytes(2, 'big') for x in hook)),
            (STR_315 - BASE, b'3.15kHz\x00'),
            (ASSIGN_AND - BASE, b'\xc9\xff'), (ASSIGN_OR - BASE, b'\xcb\x00')] + \
        [(CHO_STUB - BASE, cho), (DLY_STATES + DLY_LAST * 4 - BASE, CHO_STUB.to_bytes(4, 'big'))] + pshift + \
        [(RXPORT_AT - BASE, RXPORT_NEW)] + xg_patches(img)


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
