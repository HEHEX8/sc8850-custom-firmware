#!/usr/bin/env python3
"""第 70 回のファームの不具合の直し (実機で確かめた EFX の順の不具合とドラム画面の送り、起動時の、ない待ち行列への投函):
#22  Stereo Flanger (01 23): その更新の関数 0x26d726 (r4 = モード、r5 = 文脈、r6 = 新しいパラメーターの記録。タイプの表の
     項目 0x226fa4) は、櫛形フィルターの帰還の係数 (LSP の語 0xe7 / 0x12a と 0xe4 / 0x127。帰還のバイト +5 を 0x26f4f0 で
     抑えてから 0x26dc0a で求める) を Pre Dly / Depth / Phase が変わったときだけ書き直し、Feedback そのものが変わったときは
     書き直さない。なので Feedback だけ送ると古い係数のまま (音がパラメーターを送った順で変わる。2026-10-05 に実機で確かめた)。
     直し: 表の項目を stub に向け、stub は純正の関数を走らせてから、更新のモード 2-4 なら Depth の枝と同じく、
     いまの帰還で 0x26dc0a を呼ぶ。
#24  Bass Multi (04 05): 0x25dbb0 の OD Amp の枝は、アンプを書き直す間 LSP の語 0x165 と 0x130 を消音するが、書き戻すのは
     0x130 だけ。0x165 は EQ Mid の係数なので、EQ M のパラメーターを送り直すまで EQ Mid の持ち上げ / 削りが失われる
     (2026-10-05 に実機で確かめた: 2 kHz の切れ込みが 5.1 dB 浅い)。直し: 消音する語 (定数プール 0x25e1fa、ここだけで読む)
     を 0x165 -> 0x130 にし、アンプの語を 2 回消音して EQ には触らない。

#28  DRUM 画面の [DEC]+[INC] の送り (0x289dba -> 0x290518、r4 = SubNum、r5 = パラメーター ID) は、パラメーター ID を画面の
     項目の表 0x278414 から、SubNum を仮のパラメーター 910 から取る。ドラムセットの番号 (パラメーター 195、TONE NUMBER、40 1x 00)
     では、これはドラムパートでない (キー / パート A01): 本体はドラムパートのセットでなく、パート A01 自身の音色を送る
     (2026-10-07 に Build 0028 の実機で確かめた: パート 10 が 00 19 のとき 40 11 00 = 00 00)。
     [INC] でセットを変えるときは 0x289fd2 でパートを選ぶ。直し: 送りの末尾の呼び出し (定数プール 0x289eb4 = 0x290518) を stub に
     通し、パラメーター 195 なら [INC] と同じく 0x289fd2 からパートを取る。
#29  パネルの [DEC]+[INC] は、項目の番地への RQ1 を組み (0x274324、バッファー *(0x1054328))、本体自身の入力へ投函して値を送る。
     出ていくのは RQ1 への返事 (DT1)。EDIT ALL の M.Tune (パラメーター 0x71、番地 0C 10 00) と U.INST の 8 項目
     (0x146-0x14d、40 4x 30-37) は RQ1 の処理が答えない番地なので、説明書 (p.136) ではどちらも送れるとあるのに何も出ない
     (2026-10-07 に実機で確かめた)。直し: 組み立ての呼び出し (定数プール 0x2730b8) を stub に通す:
     M.Tune なら RQ1 を GS の Master Tune 40 00 00 (パネルの M.Tune が変えるもの。RQ1 の処理が答え、その返事がほかの項目と
     同じく出ていく) への RQ1 に替える。U.INST なら値を読み (読み出し 0x296d52、SubNum は番地のパートの 4 ビットとポートから
     戻す)、項目自身の番地で DT1 を組み、GS のこだま 0x21cb4c と同じく出力の待ち行列 2 へ投函する。
#37  実機では、音が通った後に、システムのリバーブの帰還のループが数 LSB のリミットサイクル (24 ビットの出力で -4..+4、
     -126 dBFS、広帯域、左右は無相関) に落ち着くことがある: SC8850_XG_BRIDGE.mid や非想天則の切り出しの後で約 4 回に 3 回、
     純正のファームでも (2026-10-08)。聞こえないが、出力がデジタルの無音にならない (録音の道具はそれを待つ)。Reverb Level 0 で
     すぐ消える。GS リセット、All Sound Off、リバーブの時間 / キャラクター / マクロの変更では消えず (消すのと同じくらい
     また揺り起こす)、エミュでは起きない (LSB での XP の算術が実機と違う)。直し: 50 Hz のエフェクトのタスクのコーラスの刻み
     0x25c240 の呼び出し (定数 0x26feb0、ここだけで使う) を門に通す: 全ボイスが空いて (RAM 0x10004ac = 128) 12 秒たったら、
     リバーブの出力のレベル (XP チップ 1 の IRAM3 の先 60、書き手 0x2725ca) を 0 にし、空いている間は 64 刻みごとにまた 0 にする。
     ボイスが鳴った最初の刻みで、パラメーターからレベルを書き戻す (0x10542c9 x 4)。12 秒は、LSB に届くリバーブの最長の余韻
     (Reverb Time 127、RT60 6.6 秒: 12 秒で -110 dB) より長い。パラメーターと表示はそのまま。
#35  USB の状態のタスク (0x2761fc) は、USB の線の事象 (0x81060000 / 0x81070000 / ...) を待ち行列 5 (USB MIDI の待ち行列) へ投函する。
     背面のスイッチが MIDI だと、ファームは待ち行列 0-4 しか作らない (数 0x1053344 = 5、USB なら 6) ので、電源投入時に投函
     0x25a846 は待ち行列の表の後ろのヒープの番兵 (0xffffffff) をバッファーとみなす: 0x25a87c で CPU のアドレス・エラーになり、
     処理が書き込みを飛ばした後に番兵の「添字」を進め、次のブロックの数を 2 つ減らす。目に見える害はない (エミュは起動を
     続ける) が、ヒープを壊す。直し: 投函の入口で待ち行列の番号を数と比べ、ない待ち行列への投函は捨てる (0 を返す、「投函した」扱い)。

    local/venv/bin/python tools/custom/sc8850_bugfix2.py         (xptrace の progpatch の行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG = 0x2da000                                  # プログラムのフラッシュの空き (XG の追加 0x2d9000- の後)
FLANGER_ENTRY, FLANGER_FN, FB_COEF, CLAMP = 0x226fa4, 0x26d726, 0x26dc0a, 0x26f4f0
BMULTI_MUTE_POOL = 0x25e1fa
BUILD_POOL, BUILD_FN, GETVAL, PARSE, OUTBUF, MTUNE_ID, UINST_LO, UINST_HI = 0x2730b8, 0x274324, 0x296d52, 0x258b50, 0x1012d00, 0x71, 0x146, 0x14d
SETFLAG, FLAGOBJ, FLAGBIT = 0x2942, 0xfffff154, 0x4000
TICK_POOL, TICK_FN, FREE_VOICES, GATE_RAM, LEVEL_WRITE, XP1, REV_LEVEL_SLOT, REV_LEVEL_PARAM = 0x26feb0, 0x25c240, 0x10004ac, 0x1012d20, 0x2725ca, 0xa80000, 60, 0x10542c9
# #37 の出力の門 (Build 0032-0034) は Build 0035 から外す: 元の原因 (チップ 1 のリバーブの入力の DC ブロッカーが不感帯に
# はまる) は DSP のプログラムで直した (tools/custom/sc8850_dcfix_patch.py の xp1_input_nudge、第 78 回)。門の
# コードはフラッシュに残すが使わない。
REVERB_GATE = False
IDLE_TICKS = 600                                # 50 Hz のエフェクトのタスクで 12 秒
DRUMSEND_POOL, SEND_FN, DRUM_PART_FN, TONE_ID = 0x289eb4, 0x290518, 0x289fd2, 195
QPOST, QPOST_OLD, QPOST_CONT, QCOUNT, QTABLE = 0x25a846, bytes.fromhex('e368d11f4f120537051a'), 0x25a850, 0x1053344, 0x105334c

SRC = '''
flanger:    sts.l   pr,@-r15
            mov.l   r4,@-r15
            mov.l   r5,@-r15
            mov.l   r6,@-r15
            mov.l   #FLANGER_FN,r0
            jsr     @r0
            nop
            mov.l   @r15+,r6
            mov.l   @r15+,r5
            mov.l   @r15+,r4
            mov     r4,r0
            mov     #2,r1
            cmp/hs  r1,r0
            bf      fl_ret                  ; モード 0 / 1: 何もしない
            mov     #5,r1
            cmp/hs  r1,r0
            bt      fl_ret
            mov     #25,r0
            mov.b   @(r0,r5),r5             ; 純正のコードが足す位置
            mov.b   @(5,r6),r0              ; feedback
            mov     r0,r4
            mov     #0,r6
            mov     #127,r7
            mov.l   #CLAMP,r0
            jsr     @r0
            nop
            exts.b  r0,r4
            mov.l   #FB_COEF,r0
            jsr     @r0
            nop
fl_ret:     lds.l   @r15+,pr
            rts
            nop
            .pool
qpost:      mov.l   #QCOUNT,r1              ; #35: r5 = 待ち行列の番号、r4 = メッセージ
            mov.w   @r1,r0
            cmp/hs  r0,r5
            bt      qp_drop                 ; その待ち行列はない (背面のスイッチが MIDI のときの待ち行列 5)
            mov     #104,r3                 ; 純正の入口 (0x25a846-0x25a84f)、そのあと 0x25a850 へ続く
            mov.l   #QTABLE,r1
            sts.l   macl,@-r15
            mul.l   r3,r5
            sts     macl,r5
            mov.l   #QPOST_CONT,r0
            jmp     @r0
            nop
qp_drop:    rts
            mov     #0,r0
            .pool
drumsend:   mov.w   #TONE_ID,r0             ; #28: r4 = SubNum (仮のパラメーター 910)、r5 = パラメーター ID (項目の表)。末尾の呼び出し
            cmp/eq  r5,r0
            bf      dsn_go
            sts.l   pr,@-r15
            mov.l   r5,@-r15
            mov.l   #DRUM_PART_FN,r0
            jsr     @r0                     ; ドラム画面が編集するパート ([INC] が使うのと同じ)
            nop
            mov     r0,r4
            mov.l   @r15+,r5
            lds.l   @r15+,pr
dsn_go:     mov.l   #SEND_FN,r0
            jmp     @r0
            nop
            .pool
; ===== #29: r4 = パラメーター ID、r5 = 番地のパートの 4 ビット (SubNum の 0x280dec)、r6 = RQ1 のバッファー。長さを返す =====
build:      sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov     r4,r8                   ; id
            mov     r5,r9                   ; パートの 4 ビット
            mov     r6,r10                  ; RQ1 のバッファー
            mov.l   #BUILD_FN,r0
            jsr     @r0
            nop
            mov     r0,r11                  ; 長さ (最後に返す)
            mov.w   #MTUNE_ID,r0
            cmp/eq  r8,r0
            bf      bd_ui
            mov     #0x40,r0                ; M.Tune: 0C 10 00 の代わりに GS の Master Tune 40 00 00 (4 バイト) を求める。0C 10 00 は
            mov.b   r0,@(5,r10)             ; RQ1 の処理が答えない。パネルの M.Tune はこの値
            mov     #0,r0
            mov.b   r0,@(6,r10)
            mov.b   r0,@(7,r10)
            mov     #5,r2
            mov     #0,r3
bd_m1:      mov     r2,r0
            mov.b   @(r0,r10),r0
            add     r0,r3
            add     #1,r2
            mov     r2,r0
            cmp/eq  #11,r0
            bf      bd_m1
            neg     r3,r3
            mov     #0x7f,r0
            and     r0,r3
            mov     #11,r0
            bra     bd_ret
            mov.b   r3,@(r0,r10)
bd_ui:      mov.w   #UINST_LO,r0
            cmp/ge  r0,r8
            bf      bd_ret
            mov.w   #UINST_HI,r0
            cmp/gt  r0,r8
            bt      bd_ret
            mov     r9,r0                   ; SubNum = ポート x 16 + 4 ビット x のパート (0x280dec: 1-9 -> 0-8、0 -> 9、10-15 -> 10-15)
            tst     r0,r0
            bf      bd_u1
            bra     bd_u3
            mov     #9,r5
bd_u1:      mov     #10,r1
            cmp/hs  r1,r0
            bt      bd_u2
            add     #-1,r0
bd_u2:      mov     r0,r5
bd_u3:      mov.b   @(5,r10),r0             ; 40 / 50 / 60 / 70 -> port 0-3
            shlr2   r0
            shlr2   r0
            and     #3,r0
            shll2   r0
            shll2   r0
            add     r0,r5
            mov     r8,r4
            mov.l   #GETVAL,r0
            jsr     @r0                     ; 項目の値
            nop
            mov.l   #OUTBUF,r1
            mov     r0,r7
            mov     #-16,r0                 ; F0 41 dev 42 12 + 項目の番地 + 値 + 和 F7
            mov.b   r0,@r1
            mov     #0x41,r0
            mov.b   r0,@(1,r1)
            mov.b   @(2,r10),r0
            mov.b   r0,@(2,r1)
            mov     #0x42,r0
            mov.b   r0,@(3,r1)
            mov     #0x12,r0
            mov.b   r0,@(4,r1)
            mov.b   @(5,r10),r0
            mov.b   r0,@(5,r1)
            mov     r0,r3
            mov.b   @(6,r10),r0
            mov.b   r0,@(6,r1)
            add     r0,r3
            mov.b   @(7,r10),r0
            mov.b   r0,@(7,r1)
            add     r0,r3
            mov     r7,r0
            and     #0x7f,r0
            mov.b   r0,@(8,r1)
            add     r0,r3
            neg     r3,r3
            mov     #0x7f,r0
            and     r0,r3
            mov     r3,r0
            mov.b   r0,@(9,r1)
            mov     #-9,r0
            mov.b   r0,@(10,r1)
            add     #-48,r15
            mov.l   #PARSE,r0
            mov     r1,r4
            mov     #11,r5
            mov     r15,r6
            jsr     @r0
            mov     #0,r7
            exts.w  r0,r8                   ; items
            mov     r15,r9
bd_post:    cmp/pl  r8
            bf      bd_flag
            mov.l   @r9+,r4
            mov     #2,r5                   ; 出力の待ち行列 (GS のこだま 0x21cb4c と同じ)
            mov.l   #QPOST_FN,r0
            jsr     @r0
            nop
            bra     bd_post
            add     #-1,r8
bd_flag:    add     #48,r15
            mov.l   #FLAGOBJ,r4
            mov.w   #FLAGBIT,r5
            mov.l   #SETFLAG,r0
            jsr     @r0
            nop
bd_ret:     mov     r11,r0
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ===== #37: 50 Hz のエフェクトのタスクのコーラスの刻み、その後にリバーブの出力の門 =====
revgate:    sts.l   pr,@-r15
            mov.l   #TICK_FN,r0
            jsr     @r0
            nop
            mov.l   #FREE_VOICES,r1
            mov.w   @r1,r0
            mov.w   #128,r2
            cmp/eq  r2,r0
            mov.l   #GATE_RAM,r1            ; +0 空きの刻みの数 (語)、+2 消音中 (バイト)
            bf      rg_busy
            mov.w   @r1,r0
            add     #1,r0
            extu.w  r0,r0
            mov.w   #IDLE_TICKS,r2
            cmp/eq  r2,r0
            bt      rg_mute
            mov.w   #IDLE_TICKS_RE,r2       ; その後は 64 刻みごと: また消音する (その間に書かれたレベル)
            cmp/eq  r2,r0
            bf      rg_store
            mov     r2,r0
            add     #-64,r0
            mov.w   r0,@r1
            bra     rg_ret
            nop
rg_store:   mov.w   r0,@r1
            bra     rg_ret
            nop
rg_mute:    mov.w   r0,@r1
            mov     #1,r0
            mov.b   r0,@(2,r1)
            mov     #REV_LEVEL_SLOT,r4
            mov     #0,r5
            mov.l   #XP1,r6
            mov.l   #LEVEL_WRITE,r0
            jsr     @r0
            nop
            bra     rg_ret
            nop
rg_busy:    mov     #0,r0
            mov.w   r0,@r1
            mov.b   @(2,r1),r0
            tst     r0,r0
            bt      rg_ret
            mov     #0,r0
            mov.b   r0,@(2,r1)
            mov.l   #REV_LEVEL_PARAM,r1     ; リバーブのレベルをパラメーターから戻す
            mov.b   @r1,r5
            extu.b  r5,r5
            shll2   r5
            mov     #REV_LEVEL_SLOT,r4
            mov.l   #XP1,r6
            mov.l   #LEVEL_WRITE,r0
            jsr     @r0
            nop
rg_ret:     lds.l   @r15+,pr
            rts
            nop
            .pool
'''


def build():
    src = SRC
    for k, v in dict(FLANGER_FN=FLANGER_FN, CLAMP=CLAMP, FB_COEF=FB_COEF, QCOUNT=QCOUNT, QTABLE=QTABLE, QPOST_CONT=QPOST_CONT, TONE_ID=TONE_ID, DRUM_PART_FN=DRUM_PART_FN, SEND_FN=SEND_FN, BUILD_FN=BUILD_FN, GETVAL=GETVAL, PARSE=PARSE, OUTBUF=OUTBUF,
                         MTUNE_ID=MTUNE_ID, UINST_LO=UINST_LO, UINST_HI=UINST_HI, QPOST_FN=QPOST, FLAGOBJ=FLAGOBJ, FLAGBIT=FLAGBIT, SETFLAG=SETFLAG,
                         TICK_FN=TICK_FN, FREE_VOICES=FREE_VOICES, GATE_RAM=GATE_RAM, IDLE_TICKS_RE=IDLE_TICKS + 64, IDLE_TICKS=IDLE_TICKS,
                         REV_LEVEL_SLOT=REV_LEVEL_SLOT, XP1=XP1, LEVEL_WRITE=LEVEL_WRITE, REV_LEVEL_PARAM=REV_LEVEL_PARAM).items():
        src = src.replace('#' + k, '#%d' % v)
    return SA.assemble(ORG, src)


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, labels = build()
    assert all(b == 0xff for b in rd(ORG, len(code))), 'efxfix の場所が空いていない'
    assert rd(FLANGER_ENTRY, 4) == FLANGER_FN.to_bytes(4, 'big')
    assert rd(BMULTI_MUTE_POOL, 2) == bytes.fromhex('0165')
    assert rd(QPOST, 10) == QPOST_OLD, rd(QPOST, 10).hex()
    assert rd(DRUMSEND_POOL, 4) == SEND_FN.to_bytes(4, 'big')
    assert rd(BUILD_POOL, 4) == BUILD_FN.to_bytes(4, 'big')
    assert rd(TICK_POOL, 4) == TICK_FN.to_bytes(4, 'big')
    # 0x25a846: mov.l @(0x25a84c),r0 ; jmp @r0 ; nop ; .long qpost   (mov.l は PC 相対: 遅延スロットには置かない)
    return [(ORG - BASE, code), (FLANGER_ENTRY - BASE, labels['flanger'].to_bytes(4, 'big')),
            (BMULTI_MUTE_POOL - BASE, bytes.fromhex('0130')),
            (QPOST - BASE, bytes.fromhex('d001402b0009') + labels['qpost'].to_bytes(4, 'big')),
            (DRUMSEND_POOL - BASE, labels['drumsend'].to_bytes(4, 'big')),
            (BUILD_POOL - BASE, labels['build'].to_bytes(4, 'big')),
            ] + ([(TICK_POOL - BASE, labels['revgate'].to_bytes(4, 'big'))] if REVERB_GATE else [])


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
