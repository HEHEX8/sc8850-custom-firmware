#!/usr/bin/env python3
"""不具合候補 #41 の修正: ポート C / D の旋律パートでも、コーラスとディレイの送りを両方効かせる (第 101 回)。

純正の作り (解析記録 第 100 回):
  - ボイスの送りは 4 本 (左・右・リバーブ・コーラスかディレイ)。4 本目は、ポート A / B の旋律パート (番号 0〜31) なら
    パートのセル 0x10 + 番号 にレベル 1016 で送り、XP の DSP がセルごとの係数 (CRAM のスロット 11+i = ディレイ、49+i = コーラス、
    両チップ) でコーラスとディレイの両方へ配る。係数は 50 Hz のエフェクトの処理 (状態の表 0x23ec04 の 7 番 = 0x271c8a) が、
    目標の配列 T (*0x10542d8: T[i] = パート i のディレイ +0x412、T[32+i] = コーラス +0x3aa、内蔵 ROM 0x94a8 が作る) へ 1 刻みずつ近づける。
  - ポート C / D のパート (番号 32〜63) とドラムはセルを持たず、4 本目をコーラス (0x3d) かディレイ (0x30) の片方にする
    (フラッシュ 0x206f04、パートの +0x424 が 2 ならディレイ)。ディレイがあるとコーラスが捨てられる (#41、実機で確定)。

修正 (空いているセルの貸し出し):
  - セル i は、持ち主のパート i がドラム (+0x14 が 0 でない)・EFX (+0x41a)・出力先 ≠ 0 (+0x419)・送りが両方 0 のどれかなら、
    実際には何も運んでいない。そのセルを、コーラスとディレイの両方が 0 でないポート C / D の旋律パートに貸す。
  - XP のセルは、そのフレームに誰も送らなければ消されず前の値を保つ (エミュの模型。実機の Build 0068 で、鳴っている音を
    セルから外したら最後の値が借り手の係数で鳴り続けた)。なのでボイスの送り先をセルから外さず、レベルだけを 0 / 1016 にする。
  - NOTE (0x206f7e の分かれ道を差し替え): 借りているパートは借りたセルへ (レベル 1016)。自分のセルを貸しているパート A / B は
    直接の道 (送りは両方 0 なので、コーラスのセル 0x3d にレベル 0) へ。ほかは純正のまま。
  - TICK (状態の表の 9 項目をすべてこれに、20 ms ごと):
    (1) 持ち主が使い始めたセルを取り返し、両方要るポート C / D のパートに空いているセルを貸す。借り手が要らなくなっても返さない
        (係数が借り手の今の値に従うので、コーラスだけ・ディレイだけでも正しく鳴る)。
    (2) 貸し出しがあるか変わった回だけ、T を持ち主か借り手の値で作り直す。
    (3) 変わった回と 8 回に 1 回、セル 0x10-0x2f に送っているボイスを表に合わせる: セルの使い手 (借り手、貸していなければ
        持ち主) のボイスはレベル 1016、ほかはレベル 0 (送り先はそのまま)。SERV の写し戻しで上書きされても次の見回りで直る。
    (4) 状態が 7 か T を変えたときだけ、係数を近づける 0x271c8a を呼んでその値を返す。ほかは 0 (純正の 0x271c86 と同じ)。
  - 貸し借りが無い限り、XP への書き込みも状態の移り方も純正と同じ。追加の処理は (1) の見回りだけ (約 0.16 ms / 20 ms)。
  - 直せないもの: ドラム (楽器ごとにコーラス量とディレイ量の比が違うので、パートのセルでは表せない)。空きセルが足りないとき
    (両方使うポート C / D のパートが、空いているセルより多いとき) は、足りない分が純正のまま。貸し借りが変わる前から鳴っている
    借り手の音は、純正の道 (片方だけ) のまま。持ち主が取り返したとき、借り手の鳴っている音はコーラスもディレイも無くなる。

RAM (起動時に 0 にされる 0x1050000-0x1080000 の中。液晶の差分の表 0x1078000-0x1078b50 (sc8850_bitmapfx.py) と
USB 書き換えの RAMCODE 0x1079000- (sc8850_usbflash.py) の間で、どの改造も使わない。0x1063a80- はメーターの出力が使う):
  CELLOF[64] 0x1078e00 (パート番号 → 借りたセル + 1、0 = なし)、BORROW[32] 0x1078e40 (セル → 借り手のパート番号 + 1)、
  COUNTER 0x1078e60 (見回りの回数)。

    local/venv/bin/python tools/custom/sc8850_sendlend.py > patch.txt      (xptrace の progpatch 行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
from sh2asm import assemble  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2dec00, 0x2df400            # 空きフラッシュ (0x2de294-0x2e0000 は純正もどのビルドも 0xff)
NOTE_HOOK, NOTE_BACK = 0x206f7e, 0x206f9c  # 0x206f04 の旋律パートの分かれ道 (r5 = セル番号 / 0xfe ディレイ / 0xff コーラス)
STATE_TABLE, STATE_COUNT = 0x23ec04, 9     # 0x271c6e が *0x10542d4 で引く表 (7 番だけ 0x271c8a、ほかは 0 を返す 0x271c86)
RAMP, IDLE = 0x271c8a, 0x271c86
T_PTR, C_PTR = 0x10542d8, 0x10542dc        # 係数の目標 / 今の値の配列へのポインター
STATE = 0x10542d4                          # 状態の番号 (7 = 係数の更新中)
PART_BASE_PTR, PART_STRIDE = 0x1052850, 0x450
VOICE0, VOICE_STRIDE, VOICES = 0x1022024, 0x1e4, 128
CELLOF, BORROW, COUNTER = 0x1078e00, 0x1078e40, 0x1078e60


def note_stub():
    """0x206f7e から: r4 = パート、r6 = 0xfe、r11 = 0xff。r5 を決めて 0x206f9c へ戻る (r0-r3 だけ使う)。"""
    return f'''
            mov.b   @(15,r4),r0
            extu.b  r0,r0                   ; r0 = パート番号
            mov.l   #{CELLOF:#x},r1
            mov.b   @(r0,r1),r2
            extu.b  r2,r2
            tst     r2,r2
            bt      nocell
            add     #-1,r2
            bra     back
            mov     r2,r5                   ; 借りたセル
    nocell: mov     #32,r3
            cmp/ge  r3,r0
            bt      portcd
            mov.l   #{BORROW:#x},r1
            mov.b   @(r0,r1),r2
            tst     r2,r2
            bt      own
            bra     back
            mov     r11,r5                  ; 自分のセルを貸している: 直接の道 (送りは両方 0)
    own:    bra     back
            mov     r0,r5                   ; 純正: 自分のセル
    portcd: mov.w   #0x424,r0               ; 純正: +0x424 が 2 ならディレイ、ほかはコーラス
            mov.b   @(r0,r4),r0
            extu.b  r0,r0
            cmp/eq  #2,r0
            bf      cho
            bra     back
            mov     r6,r5
    cho:    mov     r11,r5
    back:   mov.l   #{NOTE_BACK:#x},r3
            jmp     @r3
            nop
    '''


def tick_stub():
    """状態の表から呼ばれる (r0 を新しい状態として返す)。貸し借りが無く何も変わらない回は、純正と同じく状態 7 のときだけ
    係数の関数を呼ぶ。"""
    return f'''
    tick:   mov.l   #{T_PTR:#x},r0
            mov.l   @r0,r0
            tst     r0,r0
            bt      idle
            mov.l   #{C_PTR:#x},r0
            mov.l   @r0,r0
            tst     r0,r0
            bt      idle
            mov.l   #{PART_BASE_PTR:#x},r0
            mov.l   @r0,r0
            tst     r0,r0
            bf      go
    idle:   rts
            mov     #0,r0
    go:     mov.l   r14,@-r15
            mov.l   r13,@-r15
            mov.l   r12,@-r15
            mov.l   r11,@-r15
            mov.l   r10,@-r15
            mov.l   r9,@-r15
            mov.l   r8,@-r15
            sts.l   pr,@-r15
            sts.l   macl,@-r15
            mov     r0,r13                  ; r13 = パートの先頭
            mov.w   #{PART_STRIDE:#x},r12
            mov.l   #{BORROW:#x},r11
            mov.l   #{CELLOF:#x},r10
            mov     #0,r6                   ; r6 = 貸し借りが変わった
            mov     #0,r5                   ; r5 = 貸し出しがある

            ; (1a) 持ち主が使い始めたセルを取り返す (借り手の要不要では返さない: 係数は借り手の今の値に従う)
            mov     #0,r8
    s1:     mov     r8,r0
            mov.b   @(r0,r11),r1
            extu.b  r1,r1
            tst     r1,r1
            bt      s1n
            mov     r1,r14                  ; r14 = 借り手 + 1
            bsr     partaddr
            mov     r8,r4
            bsr     lendable
            mov     r0,r4
            bf      s1rel
            bra     s1n
            or      r14,r5
    s1rel:  mov     #0,r1
            mov     r8,r0
            mov.b   r1,@(r0,r11)            ; BORROW[i] = 0
            mov     r14,r0
            add     #-1,r0
            mov.b   r1,@(r0,r10)            ; CELLOF[p] = 0
            mov     #1,r6
    s1n:    add     #1,r8
            mov     #32,r0
            cmp/ge  r0,r8
            bf      s1

            ; (1b) 両方要るポート C / D のパートに、空いているセルを貸す (r7 = パート、足して進める)
            mov     #32,r8
            bsr     partaddr
            mov     r8,r4
            mov     r0,r7
    s2:     mov     r8,r0
            mov.b   @(r0,r10),r1
            tst     r1,r1
            bf      s2n                     ; もう借りている
            mov.w   #0x3aa,r0
            mov.b   @(r0,r7),r1
            tst     r1,r1
            bt      s2n                     ; コーラス 0 (すぐ飛ばす)
            bsr     needs
            mov     r7,r4
            bf      s2n
            mov     #0,r14
    s2f:    mov     r14,r0
            mov.b   @(r0,r11),r1
            tst     r1,r1
            bf      s2fn
            bsr     partaddr
            mov     r14,r4
            bsr     lendable
            mov     r0,r4
            bf      s2fn
            mov     r8,r1
            add     #1,r1
            mov     r14,r0
            mov.b   r1,@(r0,r11)            ; BORROW[i] = p + 1
            mov     r14,r1
            add     #1,r1
            mov     r8,r0
            mov.b   r1,@(r0,r10)            ; CELLOF[p] = i + 1
            bra     s2n
            mov     #1,r6
    s2fn:   add     #1,r14
            mov     #32,r0
            cmp/ge  r0,r14
            bf      s2f
    s2n:    add     r12,r7
            add     #1,r8
            mov     #64,r0
            cmp/ge  r0,r8
            bf      s2

            ; 貸し借りが 1 つも無く、何も変わっていなければ T は純正 (0x94a8) のまま: (2) (3) を飛ばす
            or      r6,r5
            tst     r5,r5
            bt/s    s5
            mov     #0,r5                   ; r5 = T を変えた

            ; (2) T を作り直す (貸していないセルは 0x94a8 と同じ値)
            mov.l   #{T_PTR:#x},r0
            mov.l   @r0,r14
            mov     #0,r8
            mov     r13,r7                  ; r7 = 持ち主のパート
    s3:     mov     r8,r0
            mov.b   @(r0,r11),r4
            extu.b  r4,r4
            tst     r4,r4
            bt/s    s3own
            mov     r7,r1
            add     #-1,r4
            bsr     partaddr
            nop
            mov     r0,r1                   ; 借り手のパート
    s3own:  mov.w   #0x412,r0
            mov.b   @(r0,r1),r2
            mov     r8,r0
            mov.b   @(r0,r14),r3
            cmp/eq  r2,r3
            bt      s3a
            mov     #1,r5
            mov.b   r2,@(r0,r14)            ; T[i] = ディレイ
    s3a:    mov.w   #0x3aa,r0
            mov.b   @(r0,r1),r2
            mov     r8,r0
            add     #32,r0
            mov.b   @(r0,r14),r3
            cmp/eq  r2,r3
            bt      s3b
            mov     #1,r5
            mov.b   r2,@(r0,r14)            ; T[32 + i] = コーラス
    s3b:    add     r12,r7
            add     #1,r8
            mov     #32,r0
            cmp/ge  r0,r8
            bf      s3

            ; (3) 見回り (変わった回と、8 回に 1 回): セル 0x10-0x2f に送っているボイスを表に合わせる。
            ;     セルの使い手 (借り手、貸していなければ持ち主) のボイスはレベル 1016、ほかはレベル 0 (同じセルのまま:
            ;     XP のセルは誰も送らないと前の値を保つので、送り先は外さない)
            mov.l   #{COUNTER:#x},r1
            mov.b   @r1,r0
            add     #1,r0
            mov.b   r0,@r1
            tst     #7,r0
            bt      s4go
            tst     r6,r6
            bt      s5
    s4go:   mov.l   #{VOICE0:#x},r14
            mov     #0,r8
    s4:     mov.w   #0x114,r0
            mov.l   @(r0,r14),r1            ; ボイスのパート
            mov     r1,r2
            sub     r13,r2
            mov.l   #{64 * PART_STRIDE:#x},r3
            cmp/hs  r3,r2
            bt      s4n                     ; パートを指していない
            mov.b   @(15,r1),r0
            extu.b  r0,r0
            mov     r0,r4                   ; r4 = パート番号
            mov.w   #0xf2,r0
            mov.w   @(r0,r14),r2
            extu.w  r2,r2                   ; r2 = 4 本目の送り (レベル << 6 | セル)
            mov     r2,r3
            mov     #0x3f,r0
            and     r0,r3
            add     #-16,r3                 ; r3 = セル番号 (0x10-0x2f なら 0-31)
            mov     #32,r0
            cmp/hs  r0,r3
            bt      s4n                     ; パートのセルではない
            mov     r3,r0
            mov.b   @(r0,r11),r1
            extu.b  r1,r1                   ; r1 = BORROW[セル]
            tst     r1,r1
            bt      s4own
            add     #-1,r1
            cmp/eq  r4,r1
            bt      s4on                    ; 借り手のボイス
            bra     s4off
            nop
    s4own:  cmp/eq  r4,r3
            bf      s4off                   ; 貸していないセルに、持ち主でないボイス (返した借り手)
    s4on:   mov     #-64,r0
            and     r2,r0                   ; レベル
            tst     r0,r0
            bf      s4n
            mov.w   #0xfe00,r0              ; レベル 0 → 1016
            bra     s4w
            or      r0,r2
    s4off:  mov     #-64,r0
            and     r2,r0
            tst     r0,r0
            bt      s4n
            mov     #0x3f,r0
            and     r0,r2                   ; レベル 1016 → 0 (セルはそのまま)
    s4w:    mov.w   #0xf2,r0
            mov.w   r2,@(r0,r14)
    s4n:    mov.w   #{VOICE_STRIDE:#x},r0
            add     r0,r14
            add     #1,r8
            mov     #127,r0
            cmp/gt  r0,r8
            bf      s4

            ; (4) 状態 7 (純正の係数の更新中) か T を変えたら、係数を目標へ近づける。ほかは 0 を返す (純正の 0x271c86 と同じ)
    s5:     mov.l   #{STATE:#x},r0
            mov.l   @r0,r0
            cmp/eq  #7,r0
            bt      ramp
            tst     r5,r5
            bf      ramp
            lds.l   @r15+,macl
            lds.l   @r15+,pr
            mov.l   @r15+,r8
            mov.l   @r15+,r9
            mov.l   @r15+,r10
            mov.l   @r15+,r11
            mov.l   @r15+,r12
            mov.l   @r15+,r13
            mov.l   @r15+,r14
            rts
            mov     #0,r0
    ramp:   lds.l   @r15+,macl
            lds.l   @r15+,pr
            mov.l   @r15+,r8
            mov.l   @r15+,r9
            mov.l   @r15+,r10
            mov.l   @r15+,r11
            mov.l   @r15+,r12
            mov.l   @r15+,r13
            mov.l   #{RAMP:#x},r0
            jmp     @r0
            mov.l   @r15+,r14
            .pool

    partaddr:                               ; r4 = 番号 → r0 = パート (r12 = 間隔、r13 = 先頭)
            mulu.w  r4,r12
            sts     macl,r0
            rts
            add     r13,r0

    needs:                                  ; r4 = パート → T = コーラスとディレイを両方使う旋律パート (r0 / r1 だけ使う)
            mov.l   @(0x14,r4),r0
            tst     r0,r0
            bf      nno                     ; ドラム
            mov.w   #0x419,r0
            mov.b   @(r0,r4),r1
            tst     r1,r1
            bf      nno                     ; 出力先 ≠ 0
            add     #1,r0
            mov.b   @(r0,r4),r1
            tst     r1,r1
            bf      nno                     ; EFX
            mov.w   #0x3aa,r0
            mov.b   @(r0,r4),r1
            tst     r1,r1
            bt      nno
            mov.w   #0x412,r0
            mov.b   @(r0,r4),r1
            tst     r1,r1
            bt      nno
            rts
            sett
    nno:    rts
            clrt

    lendable:                               ; r4 = 持ち主のパート → T = セルを使っていない (r0 / r1 だけ使う)
            mov.l   @(0x14,r4),r0
            tst     r0,r0
            bf      lyes
            mov.w   #0x419,r0
            mov.b   @(r0,r4),r1
            tst     r1,r1
            bf      lyes
            add     #1,r0
            mov.b   @(r0,r4),r1
            tst     r1,r1
            bf      lyes
            mov.w   #0x3aa,r0
            mov.b   @(r0,r4),r1
            tst     r1,r1
            bf      lno
            mov.w   #0x412,r0
            mov.b   @(r0,r4),r1
            tst     r1,r1
            bf      lno
    lyes:   rts
            sett
    lno:    rts
            clrt
    '''


def code():
    note, _ = assemble(ORG, note_stub())
    tick_org = (ORG + len(note) + 15) & ~15
    tick, labels = assemble(tick_org, tick_stub())
    assert tick_org + len(tick) <= LIMIT
    return note, tick_org, tick


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: img[a - BASE:a - BASE + n]
    # 差し替える場所が純正のままであること
    assert rd(NOTE_HOOK, 16).hex() == 'e320844f30338902844fa00865039045', rd(NOTE_HOOK, 16).hex()
    assert rd(0x206f96, 6).hex() == 'a001656365b3'          # ドラムの道の戻り (残す)
    for k in range(STATE_COUNT):
        v = int.from_bytes(rd(STATE_TABLE + 4 * k, 4), 'big')
        assert v == (RAMP if k == 7 else IDLE), (k, hex(v))
    note, tick_org, tick = code()
    assert all(b == 0xff for b in rd(ORG, tick_org + len(tick) - ORG))
    # 0x206f7e: mov.l @(lit),r3 ; jmp @r3 ; nop ; (lit = NOTE の番地、0x206f84)
    hook = bytes.fromhex('d301432b0009') + ORG.to_bytes(4, 'big')
    assert (NOTE_HOOK + 6) % 4 == 0
    out = [(NOTE_HOOK - BASE, hook), (ORG - BASE, note), (tick_org - BASE, tick)]
    out += [(STATE_TABLE - BASE, b''.join(tick_org.to_bytes(4, 'big') for _ in range(STATE_COUNT)))]
    return out


def script_lines(img=None):
    out = []
    for off, data in image_patches(img):
        for k in range(0, len(data), 64):
            out.append(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
    return out


if __name__ == '__main__':
    print('\n'.join(script_lines()))
