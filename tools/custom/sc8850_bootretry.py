#!/usr/bin/env python3
"""起動時のサブ MCU との挨拶に時間切れと立ち上げ直しを足す (2026-10-21、開発版のみ。実機の試験はまだ)。

書き換えの後のウォッチドッグの再起動で、3〜4 割「起動のロゴのまま止まる」(形 C、local/builds/build75/README.md): SH はサブ MCU への
プログラムの転送 0x27607a の最初の待ち (0x276090: 受信の箱の状態 0x580001 の bit 0) で、来ない挨拶を時間切れなしで待ち続ける。
開発機は IC4 (M37640) の RESET と GP0 (ゲート・アレイ 0x6c003a の bit 0) の間にダイオードがあり、GP0 を 0 にするとサブ MCU に本当のリセットがかかる。

WAIT (usbflash の DIAG の起動の stub が 0x27607a の代わりに呼ぶ):
  1. 受信の箱の状態の bit 0 (何か届いている) を、読み捨てずに最大 POLL_MS 見張る (0x27607a も同じ読み方をする)
  2. 届いたら、そのまま 0x27607a へ (ふつうの起動: エミュでは 0x27607a に入った時点で挨拶が届いていて、待ちのループに 1 度も入らない)
  3. 届かなければ GP0 を 0 にして HOLD_MS 待ち、1 に戻す (サブ MCU のリセット) → 1 へ。TRIES 回まで
  4. それでも来なければ 0x27607a へ (純正と同じ待ち)
使うのは r0-r2 と、積んで戻す r8-r10 / pr。割り込みは起動のこの時点のまま。

    local/venv/bin/python tools/custom/sc8850_bootretry.py > patch.txt      (xptrace の progpatch 行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2de800, 0x2dec00            # 空きフラッシュ (efxswitch 0x2de500-0x2de700 の後ろ、resetfast 0x2dec00- の前)
BOOT_FN = 0x27607a
MBX_STATUS = 0x580001
GA_GP = 0x6c003a                           # bit 0 = GP0 (サブ MCU の INT0、開発機ではダイオードで RESET も)
POLL_MS, FIRST_MS, HOLD_MS, TRIES = 1000, 4000, 50, 3     # 0092: 実機の挨拶は GP0 を解いてから 1560 ms (Build 0091 の DIAG)
STATES_PER_MS = 28224
POLL_LOOP_STATES = 52                       # 見張りのループ 1 回 (0x580001 の読み出しが重い)。0090 は 26 と見積もって時間切れが 2 倍長く、
                                            # それでも 1.56 s の挨拶に届かなかった。エミュで挨拶を 3〜4.4 s 遅らせて測った値 (2026-10-21)
HOLD_LOOP_STATES = 14                       # dt + bf (BENCH 19: dt, bf/s + nop 14 ステート)

# 0x27603c-0x276180 (サブ MCU への転送: 送る 0x27603c、1 バイト受け取る 0x27605e、本体 0x27607a) を書き直したもの。判定は元の命令と同じで、
# どの待ちにも時間切れ (r9 を数える) を足した。時間切れなら入口の SP (r8) に戻り、GP0 でサブ MCU をリセットし直して最初から (TRIES 回まで)。
# あきらめたら 0 (= 転送は要らない、元の FA の道と同じ戻り値) を返して起動を続ける
SRC = f"""
wait:   mov.l   r8,@-r15
        mov.l   r9,@-r15
        mov.l   r10,@-r15
        mov.l   r11,@-r15
        mov.l   r12,@-r15
        mov.l   r13,@-r15
        mov.l   r14,@-r15
        sts.l   pr,@-r15
        mov     #{TRIES + 1},r0
        mov.l   r0,@-r15
        mov     r15,r8
        bra     start
        nop
fail:   mov     r8,r15
        mov.l   @r8,r0
        dt      r0
        bt      giveup
        mov.l   r0,@r8
        mov.l   #0x{GA_GP:x},r1
        mov.b   @r1,r0
        and     #0xfe,r0
        mov.b   r0,@r1
        mov.l   #{HOLD_MS * STATES_PER_MS // HOLD_LOOP_STATES},r2
hold:   dt      r2
        bf      hold
        mov.b   @r1,r0
        or      #1,r0
        mov.b   r0,@r1
        bra     start
        nop
giveup: bra     leave
        mov     #0,r0
; ---- 本体 (0x27607a)
start:  mov     #1,r6
        mov.l   #0x580000,r4
        mov.w   #0xe0,r11
        mov     r11,r12
        add     #26,r12             ; 0xfa
        mov.l   #{FIRST_MS * STATES_PER_MS // POLL_LOOP_STATES},r9
l1:     @TO fail@
        mov.b   @(1,r4),r0
        mov     r0,r5
        extu.b  r5,r3
        tst     r6,r3
        bt      l1
        mov.b   @r4,r13
        mov.w   #0xf0,r3
        and     r3,r5
        extu.b  r5,r7
        extu.b  r13,r14
        tst     r7,r7
        bf      l1b
        cmp/eq  r12,r14
        bf      l1b
        bra     leave               ; FA: 転送は要らない
        mov     #0,r0
l1b:    cmp/eq  r11,r7
        bf      l1
@ST 1@
        mov.l   #0x105cbd8,r13
        shll8   r14
        mov.w   #0xf0,r7
        mov.w   r14,@r13
        mov.l   #{POLL_MS * STATES_PER_MS // POLL_LOOP_STATES},r9
l2:     @TO fail@
        mov.b   @(1,r4),r0
        mov     r0,r5
        extu.b  r5,r3
        tst     r6,r3
        bt      l2
        mov.b   @r4,r14
        mov.w   #0xf0,r3
        and     r3,r5
        extu.b  r5,r5
        cmp/eq  r7,r5
        bf      l2
        extu.b  r14,r14
        mov.w   @r13,r3
        add     r14,r3
        mov.w   r3,@r13
@ST 2@
        mov.l   #0x220d3a,r2
        jsr     @r2
        nop
        mov     r0,r12
        mov.w   #0xfb,r14
l3:     bsr     getb
        nop
        cmp/eq  r14,r0
        bf      l3
@ST 3@
        mov     #2,r13
        mov.l   #0x540000,r14
        mov.l   #{POLL_MS * STATES_PER_MS // POLL_LOOP_STATES},r9
l4:     @TO fail@
        mov.b   @(1,r14),r0
        extu.b  r0,r4
        tst     r13,r4
        bf      l4
        extu.w  r12,r2
        shlr8   r2
        mov.b   r2,@r14
        mov.w   #0xfc,r11
l5:     bsr     getb
        nop
        cmp/eq  r11,r0
        bf      l5
@ST 4@
        mov.l   #{POLL_MS * STATES_PER_MS // POLL_LOOP_STATES},r9
l6:     @TO fail@
        mov.b   @(1,r14),r0
        extu.b  r0,r4
        tst     r13,r4
        bf      l6
        mov.b   r12,@r14
        mov.w   #0xfd,r10
        mov     r10,r11
        mov.w   #0xff,r12
        add     #1,r11              ; 0xfe
l7:     bsr     getb
        nop
        extu.b  r0,r3
        cmp/eq  r10,r3
        bf      l7b
@ST 5@
l8:     bsr     getb                ; FD: 転送は要らない、FF を待って 1
        nop
        extu.b  r0,r4
        cmp/eq  r12,r4
        bf      l8
@ST 7@
        bra     leave
        mov     #1,r0
l7b:    cmp/eq  r11,r3
        bf      l7
@ST 5@
        mov.l   #0x8000,r5          ; FE: 32 KiB を送る
        mov.l   #0x250674,r4
        bra     tchk
        nop
tput:   mov.l   #{POLL_MS * STATES_PER_MS // POLL_LOOP_STATES},r9
tw:     @TO fail@
        mov.b   @(1,r14),r0
        extu.b  r0,r0
        tst     r13,r0
        bf      tw
        mov.b   @r4+,r3
        mov.b   r3,@r14
tchk:   tst     r5,r5
        bf/s    tput
        add     #-1,r5
@ST 6@
        mov.l   #0x1053340,r1
        mov.l   @r1,r4
        bsr     sendb
        nop
l9:     bsr     getb
        nop
        extu.b  r0,r4
        cmp/eq  r12,r4
        bf      l9
@ST 7@
        mov     #1,r0
leave:  mov     r8,r15
        add     #4,r15
        lds.l   @r15+,pr
        mov.l   @r15+,r14
        mov.l   @r15+,r13
        mov.l   @r15+,r12
        mov.l   @r15+,r11
        mov.l   @r15+,r10
        mov.l   @r15+,r9
        rts
        mov.l   @r15+,r8
; ---- 送る (0x27603c): F0 を待ってから r4 の下位バイトを 0x540000 へ
sendb:  mov.l   r14,@-r15
        sts.l   pr,@-r15
        mov.w   #0xf0,r14
        add     #-4,r15
        mov.b   r4,@r15
sb_l:   bsr     getb
        nop
        extu.b  r0,r4
        cmp/eq  r14,r4
        bf      sb_l
        mov.b   @r15,r3
        mov.l   #0x540000,r2
        mov.b   r3,@r2
        add     #4,r15
        lds.l   @r15+,pr
        rts
        mov.l   @r15+,r14
; ---- 1 バイト受け取る (0x27605e): 状態の上位 4 ビットが 0 のバイトだけ (ほかは読み捨て)。時間切れは fail へ (SP は r8 で戻す)
getb:   mov     #1,r6
        mov.l   #0x580000,r5
        mov.w   #0xf0,r7
        mov.l   #{POLL_MS * STATES_PER_MS // POLL_LOOP_STATES},r9
gb_l:   @TO gb_to@
        mov.b   @(1,r5),r0
        extu.b  r0,r4
        mov     r4,r3
        tst     r6,r3
        bt      gb_l
        mov.b   @r5,r1
        tst     r7,r4
        bf      gb_l
        extu.b  r1,r1
        rts
        mov     r1,r0
gb_to:  mov.l   #fail_abs,r0
        jmp     @r0
        nop
"""


# 観測の版 (MODE = 'retry'      # 'log' = Build 0091 (やり直さずに記録だけ)、2026-10-21): 0090 は実機で電源投入でも USB が使えなくなった (どこかの待ちが時間切れになり、やり直しも全部失敗)。
# 手順は同じまま、時間切れでやり直さずに DIAG へ記録して待ち続ける (ふるまいは 0088 と同じ)。30 06 00 で読む:
#   +12 E0 の挨拶を受けた時刻、+24 転送を始めた時刻 (FE / FD)、+28 転送を終えた時刻 (MTU ch1 / ch2 の φ、入口から)、
#   +16〜+22 段階 0〜6 ごとに LOG_MS を越えて待った回数 (1 バイトずつ)、+23 着いた段階 (7 = 終わり)
#   段階: 0 E0 待ち、1 F0 待ち、2 FB 待ち、3 版の上位を送って FC 待ち、4 下位を送って FE / FD 待ち、5 転送、6 F0 → 設定を送って FF 待ち
MODE = 'retry'      # 'log' = Build 0091 (やり直さずに記録だけ)
LOG_MS = 250
DIAG = 0x100f000
TCNT1, TCNT2 = 0xffff8286, 0xffff82a6
LOG_TAIL = f"""
; ---- 観測: 時間切れの数を今の段階の欄に足し、数え直す (r0-r2 を使う)
tmo:    mov.l   #0x{DIAG + 16:x},r1
        mov.b   @(7,r1),r0
        extu.b  r0,r0
        mov.b   @(r0,r1),r2
        add     #1,r2
        mov.b   r2,@(r0,r1)
        mov.l   #{LOG_MS * STATES_PER_MS // POLL_LOOP_STATES},r9
        rts
        nop
; ---- 観測: 段階 r0 に着いた (1 / 5 / 6 は時刻も)。r0-r2 を使う
stg:    mov.l   #0x{DIAG + 23:x},r1
        mov.b   r0,@r1
        mov.l   #0x{DIAG + 12:x},r1
        cmp/eq  #1,r0
        bt      stamp
        mov.l   #0x{DIAG + 24:x},r1
        cmp/eq  #5,r0
        bt      stamp
        mov.l   #0x{DIAG + 28:x},r1
        cmp/eq  #6,r0
        bt      stamp
        rts
        nop
stamp:  mov.l   r1,@-r15
        mov.l   #0x{TCNT1:x},r1
        mov.w   @r1,r2
        shll16  r2
        mov.l   #0x{TCNT2:x},r1
        mov.w   @r1,r0
        extu.w  r0,r0
        or      r0,r2
        mov.l   @r15+,r1
        rts
        mov.l   r2,@r1
"""
LOG_INIT = f"""        mov.l   #0x{DIAG + 12:x},r1
        mov     #0,r0
        mov.l   r0,@r1
        mov.l   r0,@(4,r1)
        mov.l   r0,@(8,r1)
        mov.l   r0,@(12,r1)
        mov.l   r0,@(16,r1)
"""


def src(mode=None):
    mode = mode or MODE
    out, k = [], 0
    for line in SRC.split('\n'):
        st = line.strip()
        if '@TO ' in st:
            lab, tgt = line.split('@TO ')[0], line.split('@TO ')[1].strip()[:-1]
            k += 1
            if mode == 'log':
                out += [f'{lab}dt      r9', f'        bf      to{k}', '        sts.l   pr,@-r15', '        bsr     tmo', '        nop',
                        '        lds.l   @r15+,pr', f'to{k}:']
            elif tgt == 'gb_to':
                out += [f'{lab}dt      r9', f'        bt      {tgt}']
            else:
                out += [f'{lab}dt      r9', f'        bf      to{k}', '        mov.l   #fail_abs,r0', '        jmp     @r0', '        nop', f'to{k}:']
        elif st.startswith('@ST '):
            out += ['        bsr     stg', f'        mov     #{st[4:-1]},r0']
        elif st == 'mov     r15,r8':
            out += [line] + LOG_INIT.rstrip('\n').split('\n')
        else:
            out.append(line)
    s = '\n'.join(out)
    s = s.replace('        bra     tchk\n        nop\n', '        bra     tchk\n        nop\n        .pool\n')     # mov.w の届く範囲
    if mode == 'retry':
        # やり直すときは、時間切れになった段階の欄を 1 つ増やし、段階を 0 に戻す
        s = s.replace('fail:   mov     r8,r15\n', '''fail:   mov     r8,r15
        mov.l   #0x%x,r1
        mov.b   @(7,r1),r0
        extu.b  r0,r0
        mov.b   @(r0,r1),r2
        add     #1,r2
        mov.b   r2,@(r0,r1)
        mov     #0,r0
        mov.b   r0,@(7,r1)
''' % (DIAG + 16))
        s += LOG_TAIL.split('; ---- 観測: 段階')[0].split('tmo:')[0] + '; ---- 観測: 段階' + LOG_TAIL.split('; ---- 観測: 段階')[1]
    if mode == 'log':
        # 時間切れの数え始めも LOG_MS に (最初の待ちも同じ)
        s = s.replace(f'#{FIRST_MS * STATES_PER_MS // POLL_LOOP_STATES},r9', f'#{LOG_MS * STATES_PER_MS // POLL_LOOP_STATES},r9')
        s = s.replace(f'#{POLL_MS * STATES_PER_MS // POLL_LOOP_STATES},r9', f'#{LOG_MS * STATES_PER_MS // POLL_LOOP_STATES},r9')
        s += LOG_TAIL
    return s


def code(mode=None):
    s = src(mode)
    _, labels = SA.assemble(ORG, s.replace('#fail_abs', '#0x%x' % ORG))     # 1 回目で fail の番地を知る
    c, labels = SA.assemble(ORG, s.replace('#fail_abs', '#0x%x' % labels['fail']))
    assert ORG + len(c) <= LIMIT
    return c


def image_patches(img=None):
    if img is not None:
        assert all(b == 0xff for b in img[ORG - BASE:LIMIT - BASE]), 'not free'
    return [(ORG - BASE, code())]


if __name__ == '__main__':
    for o, d in image_patches():
        print(f'progpatch {o:x} ' + ' '.join(f'{b:02x}' for b in d))
