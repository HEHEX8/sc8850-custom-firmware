#!/usr/bin/env python3
"""XG の追加 (第 69 回): GS に対応するもののない XG のパラメーターを、自前の RAM の表に持ち、ファームが音符を
決める所 (ノートオンの関所 0x2098d4) かボイスを組む所 (PRON の部分コピー 0x206da0) で、近似として当てる:
  パート 08 nn 6D / 6E Velocity Limit Low / High: 範囲の外の音符は、Note Limit の外の音符と同じように落とす;
  パート 08 nn 69-6C Pitch EG Initial Level / Attack Time / Release Level / Release Time: 自前のピッチのエンベロープを
    持たない音色に、部分コピーで 1 つ与える (レベル最大で深さ 12 半音: L0 = Initial Level、T1 = Attack Time、L1-L3 = 0、
    T2-T4 = 0、L4 = Release Level、T5 = Release Time。時間はファームの TIME の表を v / 2 で引く: 2 ms .. 1.9 秒);
  #34 の直し: パート 08 nn 01 / 02 Bank Select MSB / LSB をパートごとに持つ (ファームの共有の置き場 1 つだと、後で別の
    パートの Program Number がそれを拾ってしまった)。09 / 0A Detune はパートのバイトへじかに書く;
  ドラムセットアップ 3n rr 01 / 0B / 0C / 0D / 0E / 0F Pitch Fine / Filter Cutoff / Resonance / EG Attack / Decay 1 / Decay 2: 部分
    コピーの微調整 (+0x11、セント)、TVF の cutoff (+0x2f) / resonance (+0x30) に足し、半分にして TVA の時間
    T1 / T2 / T3 (+0x5e-0x60、形のビットは残す) に足す。
表 (パートは 0x1010900、内部のパートの番号ごとに 8 B。ドラムセットアップは 0x1010c00、8 セットアップ x 128 鍵 x 8 B) は、
XG System On とすべての GS リセット (0x207f88 の呼び出し元) で元の値に戻し、合い言葉の語 (0x10108f8) で守る: セッションの
最初のリセットの前はフックが何もしないので、GS の曲には触れない。パートのパラメーターは
橋渡しのパートの分岐 (tools/custom/sc8850_xgbridge.py) が格納し、ドラムのものはドラムセットアップの処理の表
0x201a50 に、ファームの読み飛ばしの処理 (その一括のつながりはパラメーター 0D を飛ばす: バグ候補 #36) の代わりに置いた stub が格納する。

    local/venv/bin/python tools/custom/sc8850_xgextra.py [--size] > patch.txt
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_resetfast as RS  # noqa: E402
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_xgbridge as XB  # noqa: E402

BASE = 0x200000
ORG = 0x2d9000                                  # 橋渡しの後の空いたプログラムのフラッシュ (0x2d8000-)
XTRA_PART, XTRA_DRUM, MAGIC_AT, MAGIC = XB.XTRA_PART, XB.XTRA_DRUM, XB.MAGIC_AT, XB.MAGIC
COPY840, GS_RESET = 0x840, XB.GS_RESET
XG_HI, XG_CAA = XB.XG_HI, XB.XG_CAA
NOTEGATE_AT, NOTEGATE_OLD = 0x209920, bytes.fromhex('904c02ec34238b60904902ec3427895c')   # 0x2098d4 の Note Limit の検査
NOTEGATE_POOL, NOTEGATE_POOL_OLD = 0x2099bc, bytes.fromhex('03a803a9')                     # その 2 つの pool 語 (そこだけが読む)
PRON_POOL = 0x206ea0                            # = 0x840 (110 バイトの部分コピー)。0x206db4 だけが読む
GS_RESET_POOLS = (0x20616c, 0x20e848, 0x212f74, 0x21ce24, 0x21cf80, 0x21d7bc)             # 0x207f88 の pool 語 (XG On の 2 つ: XB)
DRUM_TABLE = 0x201a50                           # ドラムセットアップのパラメーター pp -> 処理 (それぞれ 4 B)
DRUM_SKIPS = {0x01: 0x21eeae, 0x0b: 0x21f028, 0x0c: 0x21f034, 0x0d: 0x21f040, 0x0e: 0x21f04c, 0x0f: 0x21f058}
DRUM_CHAIN = {0x21efc0: 0x21eeae, 0x21f070: 0x21f028}   # 00 と 0A の処理の「次」の pool 語 (一括のつながり)
DRUM_NEXT_02, DRUM_NEXT_END = 0x21eeba, 0x21dd40
PEG_DEPTH = 12000                               # レベル 127 での 1/1000 半音 (+0x18-19)
# #34: パートの処理の Bank / Program の仕事と Detune の仕事を、入口で置き換える (どの道で入っても入口を通る)
BANK_AT, BANK_OLD, BANK_PROG, BANKBUF = 0x21e3ce, bytes.fromhex('2fe64f22d517d6176351'), 0x21e43c, 0x1052ccc
DETUNE_AT, DETUNE_OLD, DETUNE_NEXT, DETBUF = 0x21e870, bytes.fromhex('d5237ffcd72563517301'), 0x21e8d0, 0x1052cce
XG_PART, XG_IGNORE = 0x1052ca4, 0x20d9f6

SRC = '''
; ===== neutral: 表を元の値に戻し、合い言葉を置く (r0-r3) =====
neutral:    mov.l   #XTRA_PART,r1
            mov.l   #0x017f4040,r2          ; ベロシティ 1-127、PEG 64 64 64 64、待っているバンクなし (#34)
            mov.l   #0x4040ffff,r3
            mov     #64,r0
nl_p:       mov.l   r2,@r1
            mov.l   r3,@(4,r1)
            add     #8,r1
            dt      r0
            bf      nl_p
            mov.l   #XTRA_DRUM,r1
            mov.l   #0x40404040,r3
            mov.w   #2048,r0                ; 8 x 128 x 8 B を long で
nl_d:       mov.l   r3,@r1
            add     #4,r1
            dt      r0
            bf      nl_d
            mov.l   #MAGIC_AT,r1
            mov.l   #MAGIC,r2
            rts
            mov.l   r2,@r1
            .pool
gs_wrap:    sts.l   pr,@-r15                ; GS リセット: 元の値に戻し、次に純正のリセット
            bsr     neutral
            nop
            lds.l   @r15+,pr
            mov.l   #GS_RESET,r0
            jmp     @r0
            nop
xgon_wrap:  sts.l   pr,@-r15                ; XG System On: 元の値に戻し、次に橋渡しの初期化 (それが GS リセットをする)
            bsr     neutral
            nop
            lds.l   @r15+,pr
            mov.l   #XGON_INIT,r0
            jmp     @r0
            nop
            .pool
; ===== vel_gate: r14 パート、r4 鍵、r13 ベロシティ -> r0 = 0 通す / 1 落とす (0x209920 の Note Limit の検査の代わり) =====
vel_gate:   mov.w   #0x3a8,r0
            mov.b   @(r0,r14),r2
            cmp/ge  r2,r4                   ; 鍵 >= Note Limit Low
            bf      vg_rej
            mov.w   #0x3a9,r0
            mov.b   @(r0,r14),r2
            cmp/gt  r2,r4                   ; 鍵 > Note Limit High
            bt      vg_rej
            mov.l   #MAGIC_AT,r1
            mov.l   @r1,r1
            mov.l   #MAGIC,r2
            cmp/eq  r2,r1
            bf      vg_ok
            mov.b   @(15,r14),r0            ; 内部のパートの番号
            extu.b  r0,r0
            shll2   r0
            shll    r0
            mov.l   #XTRA_PART,r1
            add     r0,r1
            mov.b   @r1,r2
            cmp/ge  r2,r13                  ; ベロシティ >= Velocity Limit Low
            bf      vg_rej
            mov.b   @(1,r1),r0
            cmp/gt  r0,r13                  ; ベロシティ > Velocity Limit High
            bt      vg_rej
vg_ok:      rts
            mov     #0,r0
vg_rej:     rts
            mov     #1,r0
            .pool
; ===== pron_copy: 0x206db4 で 0x840 の代わり (r0 = 110、r1 = 写し先、r2 = 写し元、r14 = ボイスの枠)。r4 = 写したもの =====
pron_copy:  sts.l   pr,@-r15
            mov.l   r4,@-r15
            mov.l   r5,@-r15
            mov.l   r6,@-r15
            mov.l   r7,@-r15
            mov.l   #FASTCOPY,r3            ; 2026-10-21: sc8850_resetfast.py の速いコピー (0x840 と同じ呼び方)
            jsr     @r3
            nop
            mov.l   #MAGIC_AT,r1
            mov.l   @r1,r1
            mov.l   #MAGIC,r2
            cmp/eq  r2,r1
            bf.far  pc_ret
            mov.w   #0x114,r0
            mov.l   @(r0,r14),r5            ; パート
            mov.b   @(14,r5),r0
            tst     #0x20,r0
            bt.far  pc_part
            and     #7,r0                   ; ドラム: セットアップの番号 (+0x0e の下位ビット、書く側の 3n の n と同じ)。0154 までは (+0x0e >> 1) & 7 で、
                                            ; セットアップ 1 が表 0、2・3 が表 1 … を引いていた (不具合 #45、Build 0155 で直した)
            shll8   r0
            shll2   r0                      ; x 0x400
            mov.l   #XTRA_DRUM,r6
            add     r0,r6
            mov.w   #0x13c,r0
            mov.b   @(r0,r14),r1            ; 鍵
            extu.b  r1,r1
            shll2   r1
            shll    r1
            add     r1,r6                   ; r6 = その鍵の 8 バイト
            mov.b   @r6,r0                  ; Pitch Fine -> 微調整 (セント)
            mov     r0,r1
            add     #-64,r1
            mov     #0x11,r0
            bsr     adj7
            nop
            mov.b   @(1,r6),r0              ; Filter Cutoff -> TVF cutoff。1 倍では鍵によって強すぎ (鍵 35 C33 で 8 kHz −32.8 / MU −15.4 dB)、
            mov     r0,r1                   ; 半分では弱すぎ (鍵 30 C0 で −21 / −36) → 0.75 倍 (2026-10-23)
            add     #-64,r1
            cmp/pl  r1
            bf      cut_dn
            bra     cut_go                  ; 上げる向きは効かせない (MU1000 はもとが上限に近く変わらない。1/4 でも DANCE のハイハットで 16 kHz +6.9 dB)
            mov     #0,r1
cut_dn:     mov     r1,r2
            shar    r2
            shar    r2
            sub     r2,r1
cut_go:     mov     #0x2f,r0
            bsr     adj7
            nop
            mov.b   @(2,r6),r0              ; Filter Resonance -> TVF の減衰 (+0x30: 大きいほど共振が弱い、64 = 自動の表)。XG の値は大きいほど強い →
            mov     #64,r1                  ; 減衰 − (値 − 64) / 2 (2026-10-23 まで値の差をそのまま足していて、レゾナンス 0 で最大の共振になった)
            sub     r0,r1
            shar    r1
            mov     #0x30,r0
            bsr     adj7
            nop
            mov.b   @(3,r6),r0              ; EG Attack -> TVA T1。XG の値は速さ: 大きいほど時間は短い (2026-10-23 まで逆に足していた)。
            mov     #0,r1                   ; MU1000 はドラムのアタックを動かしても変わらない (キック A40 / A20 / スネア A96 で 0.0 dB。8850 は 1/2 で −13 dB、
                                            ; 1/8 でも DANCE のドラムで −2 dB) → 効かせない (2026-10-23)
            mov     #0x5e,r0
            bsr     adjt
            nop
            mov.b   @(4,r6),r0              ; EG Decay 1 -> TVA T2。XG の値は速さ: 大きいほど時間は短い (2026-10-23 まで逆に足していた)
            mov     #64,r1
            sub     r0,r1
            shar    r1
            shar    r1                      ; 1/4 (1/2 では 8850 の方が強く縮んだ: キック D92 で MU1000 89 → 101 ms、8850 119 → 67 ms)
            mov     #0x5f,r0
            bsr     adjt
            nop
            mov.b   @(5,r6),r0              ; EG Decay 2 -> TVA T3。XG の値は速さ: 大きいほど時間は短い (2026-10-23 まで逆に足していた)
            mov     #64,r1
            sub     r0,r1
            shar    r1
            shar    r1                      ; 1/4 (1/2 では 8850 の方が強く縮んだ: キック D92 で MU1000 89 → 101 ms、8850 119 → 67 ms)
            mov     #0x60,r0
            bsr     adjt
            nop
pc_ret:     mov.l   @r15+,r7
            mov.l   @r15+,r6
            mov.l   @r15+,r5
            mov.l   @r15+,r4
            lds.l   @r15+,pr
            rts
            nop
            .pool
pc_part:    mov.b   @(15,r5),r0             ; パート: パートの 8 バイトから Pitch EG
            extu.b  r0,r0
            shll2   r0
            shll    r0
            mov.l   #XTRA_PART,r6
            add     r0,r6
            mov.w   #0x4040,r1
            mov.w   @(2,r6),r0
            cmp/eq  r1,r0
            bf      pc_peg
            mov.w   @(4,r6),r0
            cmp/eq  r1,r0
            bt      pc_ret2                 ; 4 つとも元の値: 何もしない
pc_peg:     mov     #0x18,r0
            mov.w   @(r0,r4),r0             ; 音色自身のピッチのエンベロープの深さ
            tst     r0,r0
            bf      pc_ret2                 ; 持っている: そのままにする
            mov.w   #PEG_DEPTH,r1
            mov     #0x18,r0
            mov.w   r1,@(r0,r4)
            mov.b   @(2,r6),r0              ; L0 = Initial Level
            mov     r0,r1
            mov     #0x1b,r0
            mov.b   r1,@(r0,r4)
            mov     #64,r1                  ; L1-L3 = 0 (音程どおり)
            mov     #0x1c,r0
            mov.b   r1,@(r0,r4)
            mov     #0x1d,r0
            mov.b   r1,@(r0,r4)
            mov     #0x1e,r0
            mov.b   r1,@(r0,r4)
            mov.b   @(4,r6),r0              ; L4 = Release Level
            mov     r0,r1
            mov     #0x1f,r0
            mov.b   r1,@(r0,r4)
            mov.b   @(3,r6),r0              ; T1 = Attack Time (TIME の表の番号 v / 2: 2 ms .. 1.9 秒)
            shlr    r0
            mov     r0,r1
            mov     #0x20,r0
            mov.b   r1,@(r0,r4)
            mov     #0,r1                   ; T2-T4 = すぐ
            mov     #0x21,r0
            mov.b   r1,@(r0,r4)
            mov     #0x22,r0
            mov.b   r1,@(r0,r4)
            mov     #0x23,r0
            mov.b   r1,@(r0,r4)
            mov.b   @(5,r6),r0              ; T5 = Release Time (v / 2)
            shlr    r0
            mov     r0,r1
            mov     #0x24,r0
            mov.b   r1,@(r0,r4)
pc_ret2:    bra     pc_ret
            nop
            .pool
; adj7: r4 + r0 のバイト += r1、0-127 に収める ; adjt: 同じことを下位 7 ビットに、ビット 7 は残す (r2, r3, r7)
adj7:       add     r4,r0
            mov.b   @r0,r2
            extu.b  r2,r2
            add     r1,r2
            cmp/pz  r2
            bt      a7_1
            mov     #0,r2
a7_1:       mov     #127,r3
            cmp/gt  r3,r2
            bf      a7_2
            mov     r3,r2
a7_2:       rts
            mov.b   r2,@r0
adjt:       add     r4,r0
            mov.b   @r0,r2
            extu.b  r2,r2
            mov     r2,r7
            mov     #-128,r3
            and     r3,r7
            mov     #127,r3
            and     r3,r2
            add     r1,r2
            cmp/pz  r2
            bt      at_1
            mov     #0,r2
at_1:       mov     #127,r3
            cmp/gt  r3,r2
            bf      at_2
            mov     r3,r2
at_2:       or      r7,r2
            rts
            mov.b   r2,@r0
            .pool
; ===== ドラムセットアップの処理 (r4 = データのバイト。0x1052caa を進める。r0 = 次の処理) =====
d01:        mov     #0,r5
            mov.l   #DRUM_NEXT_02,r6
            bra     dstore
            nop
d0b:        mov     #1,r5
            mov.l   #d0c,r6
            bra     dstore
            nop
d0c:        mov     #2,r5
            mov.l   #d0d,r6
            bra     dstore
            nop
d0d:        mov     #3,r5
            mov.l   #d0e,r6
            bra     dstore
            nop
d0e:        mov     #4,r5
            mov.l   #d0f,r6
            bra     dstore
            nop
d0f:        mov     #5,r5
            mov.l   #DRUM_NEXT_END,r6
dstore:     mov.l   #MAGIC_AT,r1
            mov.l   @r1,r1
            mov.l   #MAGIC,r2
            cmp/eq  r2,r1
            bf      ds_skip
            mov.l   #XG_HI,r1
            mov.b   @r1,r0
            and     #0x0f,r0
            mov     #8,r1
            cmp/hs  r1,r0
            bt      ds_skip                 ; セットアップ 8 以上: #32 の空のもの
            shll8   r0
            shll2   r0                      ; セットアップ x 0x400
            mov.l   #XTRA_DRUM,r1
            add     r0,r1
            mov.l   #XG_CAA,r2
            mov.w   @r2,r0
            extu.w  r0,r0
            shlr8   r0                      ; 鍵
            shll2   r0
            shll    r0
            add     r0,r1
            add     r5,r1
            mov     r4,r0
            mov.b   r0,@r1
ds_skip:    mov.l   #XG_CAA,r1
            mov.w   @r1,r3
            add     #1,r3
            mov.w   r3,@r1
            rts
            mov     r6,r0
            .pool
; ===== #34: XG の Bank Select MSB / LSB (08 nn 01 / 02) を、共有の置き場 0x1052ccc 1 つでなくパートごとに =====
; 0x21e3ce の代わり (r4 = データのバイト)。01 / 02 はパートの追加のバイト +6 / +7 (0xff = なし) と純正の
; 置き場に置く。03 (Program Number) は、パート自身の待っている値から、なければ今のバンクから置き場を埋め
; (ドラムのパート -> 127 / 0、SFX のマップ -> 64 / 0、ほかは 0 / バンクのバイト +0x39c)、それから 0x21e43c の純正のプログラムのコードを走らせる。
bank:       mov.l   #XG_CAA,r5
            mov.w   @r5,r3
            extu.w  r3,r3
            mov     r3,r0
            add     #1,r3
            mov.w   r3,@r5
            and     #0xff,r0
            mov.l   #BANKBUF,r6
            cmp/eq  #1,r0
            bt      bk_msb
            cmp/eq  #2,r0
            bt      bk_lsb
            cmp/eq  #3,r0
            bt      bk_prog
            mov.l   #XG_IGNORE,r0
            rts
            nop
bk_msb:     mov.b   r4,@r6
            bra     bk_keep
            mov     #6,r7
bk_lsb:     mov     r4,r0
            mov.b   r0,@(1,r6)
            mov     #7,r7
bk_keep:    sts.l   pr,@-r15
            bsr     bk_slot                 ; r1 = パートの追加の項目、表がなければ 0
            nop
            lds.l   @r15+,pr
            tst     r1,r1
            bt      bk_next
            mov     r7,r0
            mov.b   r4,@(r0,r1)
bk_next:    mov.l   #bank,r0
            rts
            nop
bk_prog:    sts.l   pr,@-r15
            bsr     bk_slot
            nop
            lds.l   @r15+,pr
            tst     r1,r1
            bt      bk_go                   ; 表がない: 純正の置き場をそのまま
            mov.l   #XG_PART,r2
            mov.l   @r2,r2                  ; パート
            mov.b   @(14,r2),r0
            tst     #0x20,r0
            bt      bk_nodrum
            mov     #127,r3                 ; ドラム: 127 / 0
            bra     bk_cur
            mov     #0,r5
bk_nodrum:  mov.w   #0x415,r0
            mov.b   @(r0,r2),r0
            cmp/eq  #125,r0
            bf      bk_norm
            mov     #64,r3                  ; SFX のマップ: 64 / 0
            bra     bk_cur
            mov     #0,r5
bk_norm:    mov     #0,r3                   ; 普通: 0 / バンクのバイト
            mov.w   #0x39c,r0
            mov.b   @(r0,r2),r5
bk_cur:     mov.b   @(6,r1),r0              ; 待っている MSB、なければ今のもの
            cmp/eq  #-1,r0
            bt      bk_m
            mov     r0,r3
bk_m:       mov.b   @(7,r1),r0
            cmp/eq  #-1,r0
            bt      bk_l
            mov     r0,r5
bk_l:       mov.b   r3,@r6
            mov     r5,r0
            mov.b   r0,@(1,r6)
            mov     #-1,r0                  ; 当てた: 待っているものなし
            mov.b   r0,@(6,r1)
            mov.b   r0,@(7,r1)
bk_go:      mov.l   r14,@-r15               ; 0x21e3ce の純正の前置き (prologue)、r6 = 置き場、r4 = プログラム
            sts.l   pr,@-r15
            mov.l   #BANK_PROG,r0
            jmp     @r0
            nop
; bk_slot: r1 = XTRA_PART + 8 x 今のパートの番号、表が置かれていなければ 0 (r0, r2)
bk_slot:    mov.l   #MAGIC_AT,r1
            mov.l   @r1,r1
            mov.l   #MAGIC,r2
            cmp/eq  r2,r1
            bf      bs_none
            mov.l   #XG_PART,r1
            mov.l   @r1,r1
            mov.b   @(15,r1),r0
            extu.b  r0,r0
            shll2   r0
            shll    r0
            mov.l   #XTRA_PART,r1
            rts
            add     r0,r1
bs_none:    rts
            mov     #0,r1
            .pool
; ===== #34: Detune MSB / LSB (08 nn 09 / 0A) をパートの detune のバイト +0x3a3 へじかに書く (0x21e870 の代わり) =====
detune:     mov.l   #XG_CAA,r5
            mov.w   @r5,r3
            extu.w  r3,r3
            mov     r3,r0
            add     #1,r3
            mov.w   r3,@r5
            and     #0xff,r0
            mov     r0,r7
            exts.b  r4,r4
            mov     #15,r1
            cmp/gt  r1,r4
            bf      dt_c
            mov     r1,r4                   ; 桁 0-15 (純正のコードと同じ)
dt_c:       mov.l   #XG_PART,r2
            mov.l   @r2,r2
            mov.w   #0x3a3,r0
            add     r0,r2                   ; r2 = &detune
            mov.b   @r2,r3
            extu.b  r3,r3
            mov     r7,r0
            cmp/eq  #9,r0
            bt      dt_msb
            cmp/eq  #10,r0
            bt      dt_lsb
            mov.l   #XG_IGNORE,r0
            rts
            nop
dt_msb:     mov.l   #DETBUF,r1              ; 純正の置き場にも
            mov.b   r4,@r1
            mov     #15,r1
            and     r1,r3
            shll2   r4
            shll2   r4
            or      r4,r3
            mov.b   r3,@r2
            mov.l   #detune,r0
            rts
            nop
dt_lsb:     mov.l   #DETBUF,r1
            mov     r4,r0
            mov.b   r0,@(1,r1)
            mov     #-16,r1
            and     r1,r3
            or      r4,r3
            mov.b   r3,@r2
            mov.l   #DETUNE_NEXT,r0
            rts
            nop
            .pool
'''


def build():
    xb_image, xb_labels = XB.build()
    assert XB.ORG + len(xb_image) <= ORG, '橋渡しが追加の場所まで伸びた'
    consts = dict(XTRA_PART=XTRA_PART, XTRA_DRUM=XTRA_DRUM, MAGIC_AT=MAGIC_AT, MAGIC=MAGIC, COPY840=COPY840, FASTCOPY=RS.ORG, GS_RESET=GS_RESET,
                  XGON_INIT=xb_labels['xgon_init'], XG_HI=XG_HI, XG_CAA=XG_CAA, DRUM_NEXT_02=DRUM_NEXT_02, DRUM_NEXT_END=DRUM_NEXT_END,
                  PEG_DEPTH=PEG_DEPTH, BANKBUF=BANKBUF, DETBUF=DETBUF, XG_PART=XG_PART, XG_IGNORE=XG_IGNORE, BANK_PROG=BANK_PROG,
                  DETUNE_NEXT=DETUNE_NEXT)
    names = set(__import__('re').findall(r'#([A-Za-z_]\w*)', SRC)) - set(consts)
    code, labels = SA.assemble(ORG, XB._subst(SRC, dict(consts, **{n: 0x7fff0000 + 4 * i for i, n in enumerate(sorted(names))})))   # 別々の仮の値: pool は等しい定数をまとめる
    code2, labels2 = SA.assemble(ORG, XB._subst(SRC, dict(consts, **{n: labels[n] for n in names})))
    assert len(code2) == len(code) and labels2 == labels
    return code2, labels


def image_patches(img=None):
    """純正の像に当てる直し (橋渡し自身の直しは sc8850_mods.py が当てる。こちらはその XG On の pool 語を置き換える)。"""
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, labels = build()
    L = lambda name: labels[name].to_bytes(4, 'big')
    assert all(b == 0xff for b in rd(ORG, len(code))), '追加の場所が空いていない'
    out = [(ORG - BASE, code)]
    assert rd(NOTEGATE_AT, 16) == NOTEGATE_OLD and rd(NOTEGATE_POOL, 4) == NOTEGATE_POOL_OLD
    # mov.l @(0x2099bc),r3 ; jsr @r3 ; nop ; tst r0,r0 ; bf 0x2099ea (r0 != 0: 落とす) ; nop x 3
    out.append((NOTEGATE_AT - BASE, bytes.fromhex('d326430b000920088b5f') + b'\x00\x09' * 3))
    out.append((NOTEGATE_POOL - BASE, L('vel_gate')))
    assert rd(PRON_POOL, 4) == COPY840.to_bytes(4, 'big')
    out.append((PRON_POOL - BASE, L('pron_copy')))
    for at in GS_RESET_POOLS:
        assert rd(at, 4) == GS_RESET.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, L('gs_wrap')))
    for at in XB.XGON_RESET_POOLS:
        assert rd(at, 4) == GS_RESET.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, L('xgon_wrap')))
    for at, old, name in ((BANK_AT, BANK_OLD, 'bank'), (DETUNE_AT, DETUNE_OLD, 'detune')):
        assert rd(at, 10) == old, (hex(at), rd(at, 10).hex())
        lit = ((at + 6) + 3) & ~3                                   # mov.l @(lit),r0 ; jmp @r0 ; nop ; [nop] ; lit
        code_ = (0xd000 | ((lit - ((at + 4) & ~3)) // 4)).to_bytes(2, 'big') + bytes.fromhex('402b0009')
        code_ += b'\x00\x09' * ((lit - at - len(code_)) // 2)
        out.append((at - BASE, code_ + L(name)))
    for pp, old in DRUM_SKIPS.items():
        at = DRUM_TABLE + 4 * pp
        assert rd(at, 4) == old.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, L('d%02x' % pp)))
    for at, old in DRUM_CHAIN.items():
        assert rd(at, 4) == old.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, L('d01' if old == 0x21eeae else 'd0b')))
    return out


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--size':
        code, labels = build()
        print(len(code), 'bytes;', {k: hex(v) for k, v in labels.items()})
    else:
        print('\n'.join(script_lines()))
