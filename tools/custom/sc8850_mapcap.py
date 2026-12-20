#!/usr/bin/env python3
"""ALL モードの INST MAP を「その機種として鳴らす」指定にする (2026-10-25、ユーザーの依頼)。

純正: パネルの ALL + INST MAP は全パートの TONE MAP-0 NUMBER (パートの +0x416、40 4x 01) を書くだけ。鳴るマップは
パートの LSB の欄 (+0x415 = TONE MAP NUMBER、CC#32 / 40 4x 00 が書く) で決まり、0 のときだけ +0x416 を使う。
そのため曲が CC#32 = 1〜4 を送ると、パネルの指定は効かない (CC#32 = 4 なら 8850 マップ)。

改造: LSB の欄が 1〜4 で TONE MAP-0 より大きいときは TONE MAP-0 に下げる。
ただし XG と GM2 のモードでは上限をかけない (第 117 回、ユーザーの仕様): LSB の欄が 0 なら 8850 マップ (TONE MAP-0 を使わない)、ほかはそのまま。
    SC-88Pro を選ぶ (MAP-0 = 3): CC#32 = 1 → SC-55、CC#32 = 4 → SC-88Pro
    SC-55 を選ぶ (MAP-0 = 1): CC#32 = 4 → SC-55
既定の MAP-0 は 4 (SC-8850) なので、パネルで選ばなければ純正と同じ。LSB 5 以上 (隠しの 117 / 118、XG の 119、SFX の 125) は触らない。
欄そのものは書き換えない (RQ1 は曲が送った値を返す)。下げるのは「LSB → マップ」を求める 4 か所:
    0x208c68 (r14 = パート → r4)、0x209f5e (r14 = パート → r6)、
    0x20a2b8 (ユーザー音色の道、r14 = パート +0x39c → r4)、0x20a324 (音色の道、r14 = パート +0x39c → r13)
どれも「+0x415 を読み、0 なら +0x416」の並びで、jsr で effmap を呼ぶ形に差し替える (番地は mov / shll8 / or で組む、pool なし)。
どの関数も先に PR を保存している。effmap は r0 / r3 / r4 と T だけを壊す (r3 は元と同じく LSB の欄の値)。

ALL 画面のマップの印 (液晶の右端の ▶、行 28 / 35 / 42 / 49 = 8850 / 88Pro / 88 / 55): カーソルは 0x105f1ba (語)。純正は ALL 画面に入るたびに
0x28939a がカーソルを 0 (印なし) にし、INST MAP の 0x2893a2 は「2 以上なら 1 下げ、0 / 1 なら 4」にして全パートへ入れる。そのため入り直して 1 回押すと、
今の指定によらず 8850 に戻っていた。0x28939a を呼ぶ 17 か所の pool 語を allenter に向け、カーソルをパート 1 (0x1052850 が指す、+0x416) の TONE MAP-0 にする
(1〜4 以外は 0)。入った直後に今の指定の段に ▶ が出て、押すと次の段 (8850 → 88Pro → 88 → 55 → 8850) へ進む。

パート画面の ▶ は「パラメーター 320 (LSB の欄)、0 なら 321 (TONE MAP-0)」で描く値を求めていて (0x29009c と、表示の更新 0x288952 の中の同じ並び)、
曲が CC#32 = 3 を送ると 55 を選んでいても 88Pro と出ていた。両方を dispmap (同じ規則で下げる) に通す: 0x29009c は入口を dispmap への jmp に、
0x288952 は 0x288964-0x28897c を dispmap の呼び出しに (r11 = 321 は元の pool 語 0x2889a8 から読む)。

マップにない音色: 0x20a29a はマップ → MSB の行 → PC の項目の順に引き、見つからなければ 0x20a398 で 0xffff を返す。呼び出し元 (0x20a0ea) は
「No Instrument」を出してピアノにする (純正どおり。下位のマップで鳴らすとよく起きる)。0x20a398 の pool 語 0x20a468 (= 0xffff、ここだけが使う) を
nofound の番地に変え、続く 2 語を jmp @r0 / nop にする。nofound は MSB が 0 でなく LSB の欄が 0〜4 (GS のマップ) なら MSB (+0x39c) を 0 にして
音色の道 0x20a324 から引き直す (同じ PC の基本音色)。MSB 0 でも無い、または XG (119) などはそのまま 0xffff。0x20a324 は r14 だけから引き直せる。

マップにないドラムのキット: 0x20652c は 0x206614 で 0x206d4e (r4 = マップ、r5 = PC) を呼び、0xffff なら「No Drum Set」を出して元の PC に戻す
(純正。STANDARD 1 のまま)。0x206614-0x206623 (8 命令) を kitfind の呼び出し + bf に差し替える。kitfind はマップ 1〜4 のとき、同じ系統
(PC を 8 で切った組) の中で求めた PC から下へ順に試し、見つかったキットにする (PC 27〜30 = CR-78〜TR-909 は先に 25 = TR-808。PC は 0 始まり)。
見つかったらパートの PC (+0x39d) と r13 (呼び出し元の PC) も書き換える。kitfind は結果を呼び出し元の @r15 に語で置き、見つからないとき T = 1。

外からの切り替え (第 117 回、2026-12-15): 独自の SysEx F0 41 10 45 12 30 11 00 v sum F7 (v = 1 SC-55 / 2 SC-88 / 3 SC-88Pro / 4 SC-8850) で、
全 64 パートの TONE MAP-0 と ALL 画面のカーソルを書く (mapcmd、パネルの ALL + INST MAP と同じ値。鳴っている音色は次のプログラム・チェンジから)。データなしは問い合わせだけ。どちらも返事 F0 41 10 45 12 30 7F 11 m sum F7 (m = ポート A のパート 1 の TONE MAP-0)。
送る道具: tools/hwtest/sc8850_mapset.py。
上限が効いているとき (A01 の TONE MAP-0 が 1〜3、GS か GM1) は、演奏画面の左上の規格の表示 (sc8850_modedisp.py の GS / GM1) を反転する (modedraw、Build 0153)。
上限は GS と GM1 でだけ効く。XG と GM2 (SC-8850 からの対応) ではかけない (ユーザーの仕様、Build 0153)。

    local/venv/bin/python tools/custom/sc8850_mapcap.py > patch.txt      (xptrace progpatch の行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2dbd00, 0x2dc000         # 空きフラッシュ (xgbank 0x2db800-0x2dbc00 の後ろ、usbflash 0x2dc000- の前)

SRC = '''
; ===== mapcmd: 独自の SysEx 30 11 00 [v] (usbflash の振り分けから jmp、第 117 回 2026-12-15)。この関数は ORG に置く (MAPCMD)。
;       usbflash の枠: r4 = メッセージ、r10 = データ、r11 = チェックサムのバイト。r8〜r14 と PR は振り分けが保存済み、終わりは H_SEND。
;       v = 1〜4 (55 / 88 / 88Pro / 8850): 全 64 パートの TONE MAP-0 (+0x416) と ALL 画面のカーソル 0x105f1ba を v に。
;       GS の SysEx 40 4x 01 (0x217e96) と同じく欄を書くだけで、鳴っている音色は次のプログラム・チェンジ / バンク・セレクトから変わる。
;       (パネルの INST MAP の 0x290188 は画面の処理 0x290454 を通り、ALL 画面の外から呼ぶと抜けなくなった)
;       それ以外の値・データなしは変えない。返事 30 7F 11 m (m = ポート A のパート 1 の TONE MAP-0)
mapcmd:     cmp/hs  r11,r10
            bt      m_rep
            mov.b   @r10,r0
            extu.b  r0,r9
            mov     r9,r0
            add     #-1,r0
            mov     #4,r1
            cmp/hs  r1,r0
            bt      m_rep           ; 1〜4 以外は変えない
            mov.l   #0x105f1ba,r1
            mov.w   r9,@r1          ; ALL 画面のカーソル (パネルの INST MAP が持つ値)
            mov.l   #0x1052850,r2
            mov.l   @r2,r2          ; パート 0 (A10) の先頭、0x450 ごとに 64 パート
            mov.w   #0x416,r0
            add     r0,r2
            mov.w   #0x450,r3
            mov     #64,r1
m_loop:     mov.b   r9,@r2
            dt      r1
            bf/s    m_loop
            add     r3,r2
m_rep:      mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #17,r5
            mov.l   #0x1052850,r2
            mov.l   @r2,r2
            mov.w   #0x866,r0       ; ポート A のパート 1 (内部 1 = 0x450) の +0x416
            mov.b   @(r0,r2),r0
            and     #0x7f,r0
            mov.b   r0,@r13
            add     #1,r13
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
            .pool
; ===== modedraw: 演奏画面の規格の表示 (sc8850_modedisp.py の MODE_ROUTINE の代わり、第 117 回 2026-12-15)。r4 = 1 なら必ず描く =====
;       GS / GM1 / GM2 / XG を左上 (バイト 0〜2、ドット行 11〜17) に描く (modedisp と同じ判定・同じ文字)。上限が効いているとき
;       (A01 の TONE MAP-0 が 1〜3 で、GS か GM1) は 3 文字の 7 行を反転する。前回描いた形は STATE に (文字列の番地の下位 8 ビット | 反転)
modedraw:   sts.l   pr,@-r15
            mov.l   r14,@-r15
            mov.l   r13,@-r15
            mov.l   r12,@-r15
            mov     #0,r12          ; 反転するか
            mov.l   #MD_XG_FLAG,r0
            mov.w   @r0,r0
            tst     r0,r0
            bf      md_xg
            mov.l   #0x1052850,r1
            mov.l   @r1,r1          ; パートの構造体の先頭
            mov.w   #MD_MODE_BYTE,r0
            mov.b   @(r0,r1),r0
            extu.b  r0,r0
            cmp/eq  #0x7f,r0
            bt      md_gm2
            mov     r0,r3
            mov.l   #MD_STR_GS,r14
            tst     r3,r3
            bf      md_cap
            mov.l   #MD_STR_GM1,r14
md_cap:     mov.w   #0x866,r0       ; A01 (内部 1 = 0x450) の +0x416 = TONE MAP-0
            mov.b   @(r0,r1),r0
            extu.b  r0,r0
            add     #-1,r0
            mov     #3,r2
            cmp/hs  r2,r0
            bt      md_draw         ; 1〜3 でなければ上限なし
            bra     md_draw
            mov     #1,r12
md_xg:      mov.l   #MD_STR_XG,r14
            bra     md_draw
            nop
md_gm2:     mov.l   #MD_STR_GM2,r14
md_draw:    mov.l   #MD_STATE,r1
            mov     r14,r0
            extu.b  r0,r0
            or      r12,r0
            tst     r4,r4
            bf      md_paint        ; 必ず描く
            mov.b   @r1,r2
            extu.b  r2,r2
            cmp/eq  r2,r0
            bt      md_out          ; 前回と同じ
md_paint:   mov.b   r0,@r1
            mov     #0,r13
md_ch:      mov     r13,r4
            mov     #11,r5
            mov.b   @r14+,r6
            mov.l   #MD_DRAW_CHAR,r0
            jsr     @r0             ; 7 行ぶん、バイトを丸ごと書く (前の反転は消える)
            nop
            add     #1,r13
            mov     #3,r0
            cmp/eq  r0,r13
            bf      md_ch
            tst     r12,r12
            bt      md_dirty
            mov.l   #MD_FB_ROW11,r1
            mov     #7,r2
md_row:     mov.b   @r1,r0
            xor     #0xfc,r0        ; 1 バイト = 6 ドット (ビット 7〜2)
            mov.b   r0,@r1
            mov.b   @(1,r1),r0
            xor     #0xfc,r0
            mov.b   r0,@(1,r1)
            mov.b   @(2,r1),r0
            xor     #0xfc,r0
            mov.b   r0,@(2,r1)
            dt      r2
            bf/s    md_row
            add     #27,r1
md_dirty:   mov.l   #MD_LCD_DIRTY,r1
            mov     #1,r0
            mov.w   r0,@r1
md_out:     mov.l   @r15+,r12
            mov.l   @r15+,r13
            mov.l   @r15+,r14
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ===== effmap: r4 = パート +0x39c → r4 = 鳴らすマップ (r3 = LSB の欄)。r0 / r3 / r4 を壊す =====
effmap:     mov.l   #0x1052ca0,r0   ; nocap と同じ判定をここに (effmap は PR を保存しないので bsr できない)
            mov.w   @r0,r0
            tst     r0,r0
            bf      e_raw           ; XG
            mov.l   #0x1052850,r0
            mov.l   @r0,r0
            mov.w   #0x429,r3
            add     r3,r0
            mov.b   @r0,r0
            cmp/eq  #0x7f,r0
            bt      e_raw           ; GM2
            mov     #0x79,r0        ; +0x415 = LSB の欄
            mov.b   @(r0,r4),r3
            extu.b  r3,r3
            mov     #0x7a,r0        ; +0x416 = TONE MAP-0 (ALL + INST MAP の指定)
            mov.b   @(r0,r4),r0
            extu.b  r0,r0
            tst     r3,r3
            bt      e_m0            ; LSB 0 → MAP-0 (純正どおり)
            cmp/hi  r0,r3
            bf      e_l             ; LSB <= MAP-0 → そのまま
            mov     #5,r4
            cmp/hs  r4,r3
            bt      e_l             ; LSB 5 以上 (隠し・XG・SFX) → そのまま
e_m0:       rts
            mov     r0,r4
e_l:        rts
            mov     r3,r4
e_raw:      mov     #0x79,r0        ; XG / GM2: 上限なし。LSB の欄が 0 なら 8850 マップ (TONE MAP-0 は使わない)
            mov.b   @(r0,r4),r3
            extu.b  r3,r3
            tst     r3,r3
            bf      e_l
            rts
            mov     #4,r4
; ===== nocap: 上限をかけないモードか (XG = 0x1052ca0 が 0 でない、GM2 = パートの構造体の先頭の +0x429 が 0x7f)。T = 1 ならかけない。r0 / r3 を壊す =====
;       仕様 (ユーザー、2026-12-15): 上限は GS と GM1 で効く。XG と GM2 (SC-8850 からの対応) では効かない (下位機種の実際の挙動が不明なため)
nocap:      mov.l   #0x1052ca0,r0
            mov.w   @r0,r0
            tst     r0,r0
            bf      nc_yes
            mov.l   #0x1052850,r0
            mov.l   @r0,r0
            mov.w   #0x429,r3
            add     r3,r0
            mov.b   @r0,r0
            cmp/eq  #0x7f,r0
            rts
            nop
nc_yes:     rts
            sett
; ===== effmap_p: r4 = パートの先頭 → r4 =====
effmap_p:   mov.w   #0x39c,r0
            bra     effmap
            add     r0,r4
; ===== effmap_p6: r4 = パートの先頭 → r6 (r4 も壊す) =====
effmap_p6:  sts.l   pr,@-r15
            bsr     effmap_p
            nop
            lds.l   @r15+,pr
            rts
            mov     r4,r6
; ===== allenter: ALL 画面に入るとき (0x28939a の代わり)。カーソル 0x105f1ba = パート 1 の TONE MAP-0 (1〜4 以外は 0)。r0 / r2 / r3 を壊す =====
allenter:   mov.l   #0x1052850,r2
            mov.l   @r2,r2          ; ポート A のパート 1 の先頭
            mov.w   #0x416,r0
            mov.b   @(r0,r2),r3
            extu.b  r3,r3
            mov     #5,r0
            cmp/hs  r0,r3
            bf      a_set
            mov     #0,r3
a_set:      mov.l   #0x105f1ba,r2
            rts
            mov.w   r3,@r2
            .pool
; ===== dispmap: r4 = パート → r0 = 表示するマップ (0x29009c の代わり)。パラメーター 320 / 321 を 0x296d0a で読む =====
dispmap:    sts.l   pr,@-r15
            mov.l   r14,@-r15
            mov.l   r13,@-r15
            mov     r4,r14
            mov.w   #320,r4
            mov.l   #0x296d0a,r3
            jsr     @r3
            mov     r14,r5
            mov     r0,r13          ; LSB の欄
            mov.w   #321,r4
            mov.l   #0x296d0a,r3
            jsr     @r3
            mov     r14,r5          ; r0 = TONE MAP-0
            mov     r0,r14          ; (r14 はもう使わない)
            bsr     nocap
            nop
            bf      d_cap
            mov     #4,r0           ; XG / GM2: 0 → 8850、ほかはそのまま
            tst     r13,r13
            bt      d_ret
            bra     d_ret
            mov     r13,r0
d_cap:      mov     r14,r0
            tst     r13,r13
            bt      d_ret           ; 0 → TONE MAP-0
            mov     #5,r1
            cmp/hs  r1,r13
            bt      d_l             ; 5 以上 → そのまま
            cmp/hi  r0,r13
            bt      d_ret           ; TONE MAP-0 より大きい → TONE MAP-0
d_l:        mov     r13,r0
d_ret:      mov.l   @r15+,r13
            mov.l   @r15+,r14
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ===== nofound: 0x20a398 (音色が見つからない) から jmp。r14 = パート +0x39c。基本音色 (MSB 0) で引き直す =====
nofound:    mov.b   @r14,r0
            extu.b  r0,r0
            tst     r0,r0
            bt      n_fail          ; MSB 0 でも無い → 純正どおり
            mov     #0x79,r0
            mov.b   @(r0,r14),r0    ; LSB の欄
            extu.b  r0,r0
            mov     #5,r1
            cmp/hs  r1,r0
            bt      n_fail          ; XG (119) など → 純正どおり
            mov     #0,r0
            mov.b   r0,@r14         ; MSB = 0
            mov.l   #0x20a324,r0
            jmp     @r0             ; 音色の道から引き直す
            nop
n_fail:     mov.l   #0x20a3a0,r1
            mov.l   #0xffff,r0
            jmp     @r1
            nop
            .pool
; ===== kitfind: 0x206614 から jsr。r12 = マップ、r13 = PC、r14 = パート → 結果を @r15 (呼び出し元) に、見つからなければ T = 1 =====
kitfind:    sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            extu.b  r13,r8          ; 求められた PC
            bsr     k_try
            mov     r8,r5
            bt      k_ret           ; そのまま見つかった
            extu.b  r12,r2
            add     #-1,r2
            mov     #4,r1
            cmp/hs  r1,r2
            bt      k_fail          ; マップ 1〜4 (GS) のときだけ
            mov     r8,r2
            add     #-27,r2
            cmp/hs  r1,r2
            bt      k_grp           ; PC 27〜30 でなければ系統の中を探す
            bsr     k_try
            mov     #25,r5          ; CR-78〜TR-909 → まず TR-808
            bt      k_ret
k_grp:      mov     #-8,r1
            mov     r8,r9
            and     r1,r9           ; 系統の先頭
k_next:     cmp/hi  r9,r8
            bf      k_fail
            add     #-1,r8
            bsr     k_try
            mov     r8,r5
            bf      k_next
k_ret:      mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            mov.l   #0xffff,r1
            extu.w  r0,r0
            cmp/eq  r1,r0           ; 見つからなければ T = 1
            rts
            mov.w   r0,@r15         ; 呼び出し元の @r15 に結果
k_fail:     mov.l   #0xffff,r0
            bra     k_ret
            nop
; ----- k_try: r5 = PC の候補 → 0x206d4e(r12, r5)。見つかれば T = 1、r13 とパートの PC を候補に、r0 = 結果 -----
k_try:      sts.l   pr,@-r15
            mov.l   r5,@-r15
            mov.l   #0x206d4e,r3
            jsr     @r3
            mov     r12,r4
            mov.l   @r15+,r5
            lds.l   @r15+,pr
            mov.l   #0xffff,r1
            extu.w  r0,r2
            cmp/eq  r1,r2
            bt      k_no
            mov     r5,r13
            mov.w   #0x39d,r1
            add     r14,r1
            mov.b   r5,@r1          ; パートの PC
            rts
            sett
k_no:       rts
            clrt
            .pool
'''

# (番地, 元の語, 呼ぶ入口, 呼んだ後の語 (遅延スロットの後))
MOV_R14_R4 = 0x64e3
SITES = [
    (0x208c68, '902903ec23388b029026a00100099022' '04ec644c', 'effmap_p', []),
    (0x209f5e, '903506ec636c23388b01903106ec', 'effmap_p6', []),
    (0x20a2b8, '902a044c644c634d23388b02e07a04ec644c', 'effmap', []),
    (0x20a324, '908b0d4c6ddc63dd23388f036be0e07a0dec6ddc', 'effmap', [0x6d43, 0x6be0]),   # mov r4,r13 ; mov.b @r14,r11
]
DISP_FN = 0x29009c                      # パートの表示用のマップを返す純正の処理 (入口を dispmap への jmp に)
DISP_FN_OLD = '4f227ffcd3132f41942043 0b65f1'.replace(' ', '')
REFRESH = 0x288964                      # 表示の更新 0x288952 の中の「320、0 なら 321」(13 命令)
REFRESH_OLD = '941f6d034c0b65039b1c6e0363ef23388b0365d34c0b64b36e03'
NOFOUND_AT, NOFOUND_OLD = 0x20a398, 'd033a0010009'   # mov.l @(0x20a468),r0 / bra 0x20a3a0 / nop
NOFOUND_POOL = 0x20a468                 # = 0xffff
KIT_AT = 0x206614                       # mov r13,r5 / bsr 0x206d4e / mov r12,r4 / mov.w r0,@r15 / mov.l (0xffff),r3 / extu.w / cmp/eq / bf 0x206658
KIT_OLD = '65d3b39a64c32f01d33b600d30308b19'
ALL_ENTER = 0x28939a                    # ALL 画面に入るときカーソルを 0 にする純正の処理
ALL_ENTER_POOLS = [0x287154, 0x287760, 0x287950, 0x287ba4, 0x28b5d0, 0x28b9b8, 0x28bda0, 0x28c178, 0x28c3c8, 0x28c7b0,
                   0x29078c, 0x290a9c, 0x290d00, 0x2919c0, 0x291c0c, 0x291f30, 0x292218]


MAPCMD = ORG                            # usbflash の振り分けが命令 17 でここへ跳ぶ (sc8850_usbflash.MAPCAP_CMD と同じ)


def code(romdump=False, generic=False):
    """H_RBEG / H_SEND は usbflash の振り分けのラベル (romdump の版は 16 バイト後ろへずれる: sc8850_meterout.py と同じ)。
    generic (汎用版、2026-12-16 から入れる): 振り分けに命令 17 がないので mapcmd は呼ばれないが、番地は汎用版の振り分けで組む。"""
    import re
    import sc8850_usbflash as UFL
    _, hl = UFL.build(generic, romdump)
    src = re.sub(r'#(H_RBEG|H_SEND)\b', lambda m: '#' + hex(hl['rbeg' if m.group(1) == 'H_RBEG' else 'send']), SRC)
    import sc8850_modedisp as MD
    md = dict(MD_XG_FLAG=MD.XG_FLAG, MD_MODE_BYTE=MD.MODE_BYTE, MD_STATE=MD.STATE, MD_DRAW_CHAR=MD.DRAW_CHAR,
              MD_LCD_DIRTY=MD.LCD_DIRTY, MD_FB_ROW11=0x10549f0 + 11 * 27,
              MD_STR_GS=MD.STRINGS, MD_STR_GM1=MD.STRINGS + 4, MD_STR_GM2=MD.STRINGS + 8, MD_STR_XG=MD.STRINGS + 12)
    assert (MD.X0, MD.Y0, MD.TEXT) == (0, 11, ['GS ', 'GM1', 'GM2', 'XG '])
    src = re.sub(r'#(MD_[A-Z0-9_]+)\b', lambda m: '#' + hex(md[m.group(1)]), src)
    c, labels = SA.assemble(ORG, src)
    assert labels['mapcmd'] == MAPCMD and ORG + len(c) <= LIMIT, (hex(labels['mapcmd']), len(c))
    return c, labels


def hook(at, old_len, target, after):
    """mov #0x2d,r0 / shll8 / or #hi / shll8 / or #lo / jsr @r0 / mov r14,r4 + after + nop で元の長さを埋める。"""
    assert target >> 16 == 0x2d
    w = [0xe02d, 0x4018, 0xcb00 | ((target >> 8) & 0xff), 0x4018, 0xcb00 | (target & 0xff), 0x400b, MOV_R14_R4] + after
    assert len(w) * 2 <= old_len, hex(at)
    w += [0x0009] * (old_len // 2 - len(w))
    return b''.join(x.to_bytes(2, 'big') for x in w)


def addr_words(target):
    assert target >> 16 == 0x2d
    return [0xe02d, 0x4018, 0xcb00 | ((target >> 8) & 0xff), 0x4018, 0xcb00 | (target & 0xff)]


def words(w):
    return b''.join(x.to_bytes(2, 'big') for x in w)


def jmp_to(target, old_len):
    """関数の入口を target への jmp に (PR はそのまま、target の rts で呼び出し元へ戻る)。"""
    w = addr_words(target) + [0x402b, 0x0009]
    assert len(w) * 2 <= old_len
    return words(w + [0x0009] * (old_len // 2 - len(w)))


def refresh_patch(target):
    """0x288964-0x28897d を置き換える命令: mov r0,r13 / dispmap(r4 = r13) / mov r0,r14 / mov.w 321,r11 (pool 0x2889a8)。"""
    w = [0x6d03] + addr_words(target) + [0x400b, 0x64d3, 0x6e03]
    at = REFRESH + len(w) * 2
    disp = (0x2889a8 - (at + 4)) // 2
    assert at % 2 == 0 and 0 <= disp < 256 and at + 4 + disp * 2 == 0x2889a8
    w.append(0x9b00 | disp)                 # mov.w @(0x2889a8),r11 (= 321)
    w += [0x0009] * (13 - len(w))
    return words(w)


def modedraw_addr(romdump=False, generic=False):
    """規格の表示の処理 (modedraw) の番地。sc8850_mods が modedisp の踏み台の呼び先にする。"""
    return code(romdump, generic)[1]['modedraw']


def image_patches(img=None, romdump=False, generic=False):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    assert all(b == 0xff for b in rd(ORG, LIMIT - ORG))
    c, labels = code(romdump, generic)
    out = [(ORG - BASE, c)]
    for at, old, entry, after in SITES:
        old = bytes.fromhex(old)
        assert rd(at, len(old)) == old, (hex(at), rd(at, len(old)).hex())
        out.append((at - BASE, hook(at, len(old), labels[entry], after)))
    assert rd(DISP_FN, len(bytes.fromhex(DISP_FN_OLD))) == bytes.fromhex(DISP_FN_OLD)
    out.append((DISP_FN - BASE, jmp_to(labels['dispmap'], len(bytes.fromhex(DISP_FN_OLD)))))
    assert rd(REFRESH, 26) == bytes.fromhex(REFRESH_OLD)
    out.append((REFRESH - BASE, refresh_patch(labels['dispmap'])))
    assert rd(NOFOUND_AT, 6) == bytes.fromhex(NOFOUND_OLD) and rd(NOFOUND_POOL, 4) == b'\x00\x00\xff\xff'
    out.append((NOFOUND_AT + 2 - BASE, words([0x402b, 0x0009])))   # mov.l @(0x20a468),r0 はそのまま → jmp @r0 / nop
    out.append((NOFOUND_POOL - BASE, labels['nofound'].to_bytes(4, 'big')))
    assert rd(KIT_AT, 16) == bytes.fromhex(KIT_OLD)
    bf_at = KIT_AT + 14
    disp = (0x206658 - (bf_at + 4)) // 2
    assert 0 <= disp < 128
    out.append((KIT_AT - BASE, words(addr_words(labels['kitfind']) + [0x400b, 0x0009, 0x8b00 | disp])))   # jsr @r0 / nop / bf 0x206658
    assert rd(ALL_ENTER, 8) == bytes.fromhex('e300d211000b2231')
    found = [i + BASE for i in range(len(img) - 3) if img[i:i + 4] == ALL_ENTER.to_bytes(4, 'big')]
    assert found == ALL_ENTER_POOLS, [hex(a) for a in found]
    out += [(a - BASE, labels['allenter'].to_bytes(4, 'big')) for a in ALL_ENTER_POOLS]
    return out


def script_lines(img=None, romdump=False):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img, romdump)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
