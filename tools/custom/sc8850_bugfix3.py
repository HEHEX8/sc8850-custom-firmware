#!/usr/bin/env python3
"""確定した不具合の修正の第 3 束 (2026-12-16、Build 0154、docs/不具合候補.md)。

#21  EFX の 2 択のパラメーター (スイッチ・2 択の選び・Rotary の Speed など、説明書の値は 00 / 01) に 2 以上を送ると、
     本体はその値をそのまま記録し、パネルは "On" (2 つ目) と出すのに、型ごとの更新関数は 1 だけをオンと見る (Off から 64 を送ると音は Off のまま、
     実機で確定 2026-12-16)。修正: EFX のパラメーターの入口 0x212358 が飛ぶ先 0x21426c (定数 0x212398、ここだけが読む。r4 = 値) を
     efxsw に替え、値が 2 以上で、今の EFX のタイプ (0x1052c3e = MSB、0x1052c3f = LSB) のその番地 (*0x1052af8 の下位バイト、03〜16) が 2 択なら 1 にする。
     2 択の表は local/definitions/sc8850_program.json の effectTypes から作る (形式 switch、raw / range が [0, 1]、選びが 2 つ)。
#39  XG の Part Mode (08 nn 07) の DRUM がポートを見ない: CC0 = 127 で選ぶ経路はそのポートの Drum1 (セットアップ = ポート × 2) なのに、
     Part Mode = DRUM はどのポートのパートでもセットアップ 0 (A の Drum1) にする。ポート B〜D のパートを DRUM にすると、A10 のキットと
     ドラムの編集を共有してしまう (実機で確定 2026-12-16)。DRUMS1〜4 → セットアップ 0〜3 は XG のドラム・セットアップの SysEx (30〜33) の番号と
     そろっているので変えない。修正: 値で枝分かれする 0x21e694 を pmode へ飛ばし (0x21e694: mov.l @(0x21e69c),r1 ; jmp @r1 ; nop ; nop ; .long pmode)、
     DRUM の枝 (0x21e6aa〜0x21e6dc と同じ旗の操作) を pmode の中で行い、セットアップをパートのポート × 2 にして 0x21e7ba (書き込み) へ戻る。
     DRUMS4 も直す: 純正の枝 0x21e74a は書き込みへ飛ぶ分岐がなく、次の「そのほか」の枝へ落ちてセットアップ 0 で上書きされる
     (DRUMS4 のパートが A10 と共有になる、エミュ 2026-12-16)。pmode で同じ旗の操作をしてセットアップ 3 で書く。ほかの値は純正の枝へそのまま飛ぶ。
#40  GS リセットなど CPU を長く占有する処理の直後に鳴り始めた音のエンベロープが、止まっていた時間ぶん先へ飛ぶ: SERV (100 Hz) は
     タイマー割り込みが数える経過の刻み (0x1004cfe、内蔵 ROM 0xee94 が読んで 0 に戻す) でエンベロープを進めるので、リセットの間 (約 37 ms) に
     溜まった刻みが、リセットの直後に鳴り始めた音にもそのまま掛かる (GS リセットの 20 ms 後のキックが 88 → 52 ms、実機で確定)。
     修正: GS リセットの本体 0x207f88 の戻り (0x208044〜0x208055、レジスターを戻して rts) を rstend へ飛ばし、同じ戻しのあと 0x1004cfe を 0 にする
     (リセットは鳴っている音を全部止めるので、捨てる刻みが掛かる音はない)。XG On・GM1 / GM2 On もこの本体を通る。
#42  ボイスの奪い取り (内蔵 ROM 0x7258) が、割り当てたばかりでまだ鳴っていない音 (+32 = 1、PRON のキー・オン待ち) を止める: 128 ボイスを
     超える塊では、あとの音の割り当てが前の音のボイスを奪い、奪われた音は鳴らないまま消える (実機で確定 2026-12-16、C ポートの音が鳴らない)。
     内蔵 ROM は直せないが、0x7258 だけが使う「奪い取りを始める枠」の関数ポインター 0x100059c (起動時に表 0x204354 の組から入る) を stealtop に替える。
     stealtop は 0x7258 の最初の呼び出し (戻り先 0x7276) で、呼んだのが音の割り当て (0x69c4 / 0x6c88) なら: まず離鍵した音を純正の 1 段目と同じに
     どのパートからも奪い (候補探索の表、モード 2)、足りなければ、要求したパートより優先度の高いパート (枠の番号が小さい) の列を丸ごと、
     要求したパート自身の列からは新しい側に並ぶキー・オン待ちの音を一時的に外し (+0x254 新しい側 … +0x258 古い側、+16 古い側へ / +20 新しい側へ。
     今の音 +0x26c が隠れたら 0 に)、0x7258 の本体 (0x7276〜) を呼ぶ。本体は、自分のパートの鳴っている音と、優先度の低いパートの音だけを奪う
     (純正どおり D16 の側から)。
     「鳴る前の音は奪わない」だけだと、塊の音が先に鳴っている優先度の高い音 (例: SERV_RATE.mid の A01 の試験音) を切ってしまうので、
     GS の優先度 (パート 10 > 1 > … > 16、ポート A > D) を足した。終わったら列を戻し (触った枠の今の音は、純正と同じ決め方 = 鍵が最小・同点は新しい方で選び直す)、0x7258 の戻り (0x741a) で
     残りの必要数を返す。足りなければ 0x69c4 が 1 を返し、新しい音は割り当てられずに捨てられる (純正にある道)。外した列の控えは RAM 0x1006000。

    local/venv/bin/python tools/custom/sc8850_bugfix3.py         (xptrace の progpatch の行)
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2d4000, 0x2d4800                 # 空きフラッシュ (usbfast 0x2d3000〜0x2d3fff と notefix 0x2d5000〜 の間、どの改造も使わない。後ろ半分は bugfix4)
ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))

# ----- #21 -----
EFX_ENTRY_POOL, EFX_PARAM_FN = 0x212398, 0x21426c   # 0x212358: mov.l @(0x212398),r2 ; jmp @r2 (ここだけが読む)
EFX_ADDR, EFX_TYPE = 0x1052af8, 0x1052c3e

# ----- #39 -----
PM_DISPATCH = 0x21e694                          # exts.b r4,r0 ; cmp/eq #1,r0 ; bt 0x21e6aa ; ... (r4 = Part Mode、@r14 = パートの構造体)
PM_DISPATCH_OLD = bytes.fromhex('604e880189078803891f8804893888058951a06c0009')
PM_DRUMS2, PM_DRUMS3, PM_OTHER, PM_STORE = 0x21e6de, 0x21e714, 0x21e782, 0x21e7ba   # DRUMS4 の枝 0x21e74a は使わない
PART_BASE_PTR, PORT_SPAN = 0x1052850, 16 * 0x450

# ----- #42 -----
TOP_INIT = 0x204354                             # 起動時の関数ポインターの表は (値, 番地) の組: 0x204354 = 0x2047f6 → 0x204358 = 0x100059c (奪い取りを始める枠)
ORIG_TOP = 0x2047f6
STEAL_FIRST, STEAL_BODY, STEAL_RET, NEED = 0x7276, 0x7276, 0x741a, 0x10004d8
CALLER_A, CALLER_B = 0x6ae4, 0x6e0c             # 0x7258 の戻り先: 0x69c4 (要求したパート r14) と 0x6c88 (r9)。SERV の 0x7236 の道は純正のまま
BOTTOM_PTR = 0x1000598                          # 一番下の枠を返す関数のポインター
CAND1, CAND2, CAND3 = 0x200400, 0x20040c, 0x200418   # 候補探索の表 (必要数 1 / 2 / それ以外、+0x214 で引く)
HIDE_RAM = 0x1006000                            # 控え: +0 終わりの番地、+4〜 20 B ずつ (枠、a、b、c、種類 0 = 新しい側の尻 (a 一番古い / b 一番新しい) / 1 = 丸ごと (+0x254、+0x258、+0x26c))

# ----- #40 -----
RST_EPI = 0x208044                              # GS リセット 0x207f88 の戻り: lds.l @r15+,pr ; r8〜r13 ; rts ; mov.l @r15+,r14
RST_EPI_OLD = bytes.fromhex('4f2668f669f66af66bf66cf66df6000b6ef6')
TICKS = 0x1004cfe                               # 経過の刻み (タイマー割り込みが足し、SERV が 0xee94 で読んで 0 に)


def two_valued():
    """{EFX のタイプ (MSB << 8 | LSB): 2 択のパラメーターの番地 (03〜16) のビット (番地 − 3)}"""
    j = json.load(open(os.path.join(ROOT, 'local', 'definitions', 'sc8850_program.json')))
    out = {}
    for t in j['effectTypes']:
        m = 0
        for p in t.get('params', []):
            if (p.get('format') == 'switch' or p.get('raw') == [0, 1] or p.get('range') == [0, 1]
                    or (isinstance(p.get('choices'), list) and len(p['choices']) == 2)):
                off = int(p['address'], 16) & 0xff
                assert 3 <= off <= 0x16, (t['name'], p['name'])
                m |= 1 << (off - 3)
        if m:
            out[int(t['type'], 16)] = m
    assert 0 not in out
    return out


SRC = '''
; ===== efxsw (#21): EFX のパラメーターの入口 0x212358 が飛ぶ先 (定数 0x212398) の代わり。r4 = 値。
;       値が 2 以上で、今のタイプのその番地が 2 択なら r4 = 1 にして、純正の 0x21426c へ飛ぶ。r0〜r3・r5・r6 を使う (0x21426c は r4 だけを受け取る)
efxsw:      mov     #2,r1
            cmp/hs  r1,r4
            bf      sw_out          ; 0 / 1 はそのまま
            mov.l   #EFX_ADDR,r1
            mov.w   @r1,r1
            extu.b  r1,r1
            add     #-3,r1          ; 番地 03〜16 → 0〜19
            mov     #20,r2
            cmp/hs  r2,r1
            bt      sw_out
            mov.l   #EFX_TYPE,r2
            mov.b   @r2+,r3
            extu.b  r3,r3
            shll8   r3
            mov.b   @r2,r2
            extu.b  r2,r2
            or      r2,r3           ; r3 = MSB << 8 | LSB
            mov.l   #SWTAB,r2
sw_find:    mov.w   @r2,r5
            extu.w  r5,r5
            tst     r5,r5
            bt      sw_out          ; 表の終わり (タイプ 0 = Thru には 2 択がない)
            cmp/eq  r3,r5
            bt      sw_hit
            bra     sw_find
            add     #8,r2
sw_hit:     mov.l   @(4,r2),r5      ; 2 択の番地のビット
sw_shift:   tst     r1,r1
            bt      sw_bit
            shlr    r5
            bra     sw_shift
            add     #-1,r1
sw_bit:     mov     #1,r6
            and     r6,r5
            tst     r5,r5
            bt      sw_out
            mov     #1,r4           ; 2 択に 2 以上 → 1
sw_out:     mov.l   #EFX_PARAM_FN,r0
            jmp     @r0
            nop
            .pool
; ===== pmode (#39): Part Mode の枝分かれ (0x21e694) の代わり。r4 = 値、@r14 = パートの構造体、r5 = 同じ構造体 =====
pmode:      exts.b  r4,r0
            cmp/eq  #1,r0
            bt      pm_drum
            mov.l   #PM_OTHER,r1
            cmp/eq  #3,r0
            bf      pm_n3
            mov.l   #PM_DRUMS2,r1
pm_n3:      cmp/eq  #4,r0
            bf      pm_n4
            mov.l   #PM_DRUMS3,r1
pm_n4:      cmp/eq  #5,r0
            bt      pm_d4
pm_go:      jmp     @r1
            nop
pm_d4:      mov.w   #0x3a1,r3       ; DRUMS4: 純正の枝 0x21e74a は書き込みへ飛ばずに「そのほか」の枝へ落ち、セットアップ 0 で上書きされる。
            add     r5,r3           ; 同じ旗の操作 (+0x3a1 の bit4 を立て bit5 を消し bit6 を立てる、+14 の bit5) をここで行い、セットアップ 3 で書く
            mov.b   @r3,r0
            or      #0x10,r0
            mov.b   r0,@r3
            mov.l   @r14,r2
            mov.w   #0x3a1,r3
            add     r2,r3
            mov.b   @r3,r0
            and     #0xdf,r0
            mov.b   r0,@r3
            mov.l   @r14,r2
            mov.w   #0x3a1,r3
            add     r2,r3
            mov.b   @r3,r0
            or      #0x40,r0
            mov.b   r0,@r3
            mov.l   @r14,r2
            mov.b   @(14,r2),r0
            or      #0x20,r0
            mov.b   r0,@(14,r2)
            bra     pm_set
            mov     #3,r7
pm_drum:    mov.w   #0x3a1,r3       ; 0x21e6aa〜0x21e6d2 と同じ: +0x3a1 の bit4・bit5 を立て bit6 を消す、+14 の bit5 (ドラム) を立てる
            add     r5,r3
            mov.b   @r3,r0
            or      #0x10,r0
            mov.b   r0,@r3
            mov.l   @r14,r2
            mov.w   #0x3a1,r3
            add     r2,r3
            mov.b   @r3,r0
            or      #0x20,r0
            mov.b   r0,@r3
            mov.l   @r14,r2
            mov.w   #0x3a1,r3
            add     r2,r3
            mov.b   @r3,r0
            and     #0xbf,r0
            mov.b   r0,@r3
            mov.l   @r14,r2
            mov.b   @(14,r2),r0
            or      #0x20,r0
            mov.b   r0,@(14,r2)
            mov.l   #PART_BASE_PTR,r1   ; ポート = (構造体 − 先頭) / (16 × 0x450)
            mov.l   @r1,r1
            mov     r2,r6
            sub     r1,r6
            mov.w   #PORT_SPAN,r1
            mov     #0,r7
pm_port:    cmp/hs  r1,r6
            bf      pm_set
            sub     r1,r6
            bra     pm_port
            add     #2,r7           ; セットアップ = ポート × 2
pm_set:     mov     r2,r3
            add     #14,r3
            mov.b   @r3,r0
            and     #0xe0,r0
            or      r7,r0
            mov.l   #PM_STORE,r1    ; 0x21e7ba: mov #0,r11 ; mov.b r0,@r3 ; ...
            jmp     @r1
            nop
            .pool
; ===== rstend (#40): GS リセットの本体の戻りの代わり。純正と同じ戻しのあと、リセットの間に溜まった経過の刻みを捨てる =====
rstend:     mov.l   #TICKS,r1
            mov     #0,r2
            mov.w   r2,@r1          ; r0 (戻り値) は触らない
            lds.l   @r15+,pr
            mov.l   @r15+,r8
            mov.l   @r15+,r9
            mov.l   @r15+,r10
            mov.l   @r15+,r11
            mov.l   @r15+,r12
            mov.l   @r15+,r13
            rts
            mov.l   @r15+,r14
            .pool
; ===== stealtop (#42): 0x100059c の差し替え。0x7258 の最初の呼び出しのとき、奪ってよい音だけを見せて本体を呼ぶ =====
; 規則: 1) 離鍵した音はどのパートからも奪ってよい (純正の 1 段目と同じ、まず自分で回す)。2) 押さえている音は、要求したパートと同じか優先度の低い
; パート (枠の番号が同じか大きい = A10 > A01 > … > D16) からだけ。3) 要求したパート自身のキー・オン待ちの音 (+32 = 1) は奪わない (和音の 2 音目が
; 1 音目を消さない)。優先度の高いパートの音は待ちでも奪わない (2 に含まれる)。足りなければ新しい音は捨てられる。
stealtop:   sts     pr,r1
            mov.l   #STEAL_FIRST,r2
            cmp/eq  r1,r2
            bf      st_orig
            mov.l   @r15,r1         ; 0x7258 の戻り先 = 呼んだ所
            mov.l   #CALLER_A,r2    ; 0x69c4 から: 要求したパートは r14
            cmp/eq  r1,r2
            bt/s    st_outer
            mov     r14,r11
            mov.l   #CALLER_B,r2    ; 0x6c88 から: r9
            cmp/eq  r1,r2
            bt/s    st_outer
            mov     r9,r11
st_orig:    mov.l   #ORIG_TOP,r0    ; 2 回目 (0x72da) と、SERV の 0x7236 の道は純正どおり
            jmp     @r0
            nop
st_outer:   mov.l   #NEED,r14       ; ---- 1) 離鍵した音: 純正の 1 段目 (0x7282〜) と同じ回り方 ----
            mov.l   #BOTTOM_PTR,r1
            mov.l   @r1,r1
            jsr     @r1
            nop
            mov     r0,r12          ; r12 = 一番下の枠
            mov.l   #ORIG_TOP,r0
            jsr     @r0
            nop
            mov     r0,r13          ; r13 = 一番上の枠から下へ
sa_loop:    mov     r13,r0
            mov.b   @(14,r0),r0
            tst     #0x20,r0        ; ドラムのパートは飛ばす (純正と同じ)
            bf      sa_next
            mov.w   @r14,r0
            extu.w  r0,r0
            mov.l   #CAND3,r2
            cmp/eq  #1,r0
            bf      sa_t2
            mov.l   #CAND1,r2
            bra     sa_t
            nop
sa_t2:      cmp/eq  #2,r0
            bf      sa_t
            mov.l   #CAND2,r2
sa_t:       mov.w   #0x214,r0
            mov.w   @(r0,r13),r0
            shll2   r0
            mov.l   @(r0,r2),r3
            mov     #2,r5
            jsr     @r3
            mov     r13,r4
            mov.w   @r14,r0
            tst     r0,r0
            bf      sa_next
            bra     st_ret          ; 足りた
            nop
sa_next:    cmp/eq  r13,r12
            bt      st_hide
            mov.w   #0x450,r1
            bra     sa_loop
            sub     r1,r13
st_hide:    mov.l   #PART_BASE_PTR,r1   ; ---- 2) 3) 見せない音を列から外す ----
            mov.l   @r1,r8          ; r8 = 枠 0 から上へ
            mov     #64,r9
            mov.l   #HIDE_RAM,r12
            mov     r12,r10
            add     #4,r10          ; r10 = 控えの書き込み先
st_hloop:   mov.w   #0x254,r0
            mov.l   @(r0,r8),r3     ; r3 = 一番新しい音
            cmp/hs  r11,r8          ; 要求したパートと同じか低い優先度 → 4) へ
            bt      st_pend
            add     #4,r0           ; 優先度の高いパート: 列を丸ごと隠す
            mov.l   @(r0,r8),r4
            mov.w   #0x26c,r0
            mov.l   @(r0,r8),r7
            mov     r3,r1
            or      r4,r1
            or      r7,r1
            tst     r1,r1
            bt      st_hnext
            mov     #0,r1
            mov.l   r1,@(r0,r8)     ; 今の音も 0 (0x73cc の最終手段に止めさせない)
            mov.w   #0x254,r0
            mov.l   r1,@(r0,r8)
            add     #4,r0
            mov.l   r1,@(r0,r8)
            mov.l   r8,@r10
            mov.l   r3,@(4,r10)
            mov.l   r4,@(8,r10)
            mov.l   r7,@(12,r10)
            mov     #1,r1
            mov.l   r1,@(16,r10)    ; 種類 1 = 丸ごと
            bra     st_hnext
            add     #20,r10
st_pend:    cmp/eq  r11,r8          ; 4) 要求したパート自身の、新しい側に並ぶキー・オン待ちの音を隠す (優先度の低いパートの待ちの音は奪ってよい)
            bf      st_hnext
            tst     r3,r3
            bt      st_hnext
            mov     #32,r0
            mov.b   @(r0,r3),r0
            tst     r0,r0           ; 一番新しい音が鳴っている → 隠すものなし
            bt      st_hnext
            mov     r3,r4
            mov     #0,r6
            mov.w   #0x26c,r0
            mov.l   @(r0,r8),r7     ; r7 = 今の音
st_walk:    cmp/eq  r4,r7
            bf      st_w1
            mov     #1,r6
st_w1:      mov.l   @(16,r4),r5     ; 古い側へ
            tst     r5,r5
            bt      st_wend
            mov     #32,r0
            mov.b   @(r0,r5),r0
            tst     r0,r0
            bt      st_wend         ; r5 は鳴っている = 残す音の一番新しいもの
            bra     st_walk
            mov     r5,r4
st_wend:    mov.l   r8,@r10         ; r4 = 隠す一番古い音、r3 = 一番新しい音、r5 = 残す一番新しい音 (なければ 0)
            mov.l   r4,@(4,r10)
            mov.l   r3,@(8,r10)
            mov     #0,r1
            mov.l   r1,@(16,r10)    ; 種類 0 = 新しい側の尻
            add     #20,r10
            mov.w   #0x254,r0
            tst     r5,r5
            bt      st_all
            mov.l   r5,@(r0,r8)     ; 新しい側の端 = r5
            bra     st_hc
            mov.l   r1,@(20,r5)
st_all:     mov.l   r1,@(r0,r8)     ; 列を空に
            add     #4,r0
            mov.l   r1,@(r0,r8)
st_hc:      tst     r6,r6
            bt      st_hnext
            mov.w   #0x26c,r0
            mov.l   r1,@(r0,r8)     ; 今の音が隠れたので 0
st_hnext:   mov.w   #0x450,r1
            dt      r9
            bf/s    st_hloop
            add     r1,r8
            mov.l   r10,@r12
            mov.l   #ORIG_TOP,r0
            jsr     @r0
            nop                     ; r0 = 始める枠
            mov.l   r14,@-r15       ; 0x7258 の入口と同じ積み方 (r14〜r8、PR) で本体 0x7276 へ
            mov.l   r13,@-r15
            mov.l   r12,@-r15
            mov.l   r11,@-r15
            mov.l   r10,@-r15
            mov.l   r9,@-r15
            mov.l   r8,@-r15
            mov.l   #ST_AFTER,r1
            mov.l   r1,@-r15
            mov.l   #STEAL_BODY,r1
            jmp     @r1
            nop
st_after:   mov.l   #HIDE_RAM,r11   ; 本体から戻った: 列を戻す
            mov.l   @r11,r12
            add     #4,r11
st_uloop:   cmp/hs  r12,r11
            bt      st_ret
            mov.l   @r11,r8
            mov.l   @(4,r11),r4
            mov.l   @(16,r11),r1
            tst     r1,r1
            bt      st_u0p
            mov.w   #0x254,r0       ; 種類 1: 3 つをそのまま戻す (隠した列の音は誰も止められない)
            mov.l   r4,@(r0,r8)
            mov.l   @(8,r11),r3
            add     #4,r0
            mov.l   r3,@(r0,r8)
            mov.l   @(12,r11),r7
            mov.w   #0x26c,r0
            mov.l   r7,@(r0,r8)
            bra     st_uloop
            add     #20,r11
st_u0p:     mov.w   #0x254,r0       ; 種類 0
            mov.l   @(r0,r8),r5     ; r5 = 今の新しい側の端 (本体が音を止めて変わっているかも)
            mov.l   r5,@(16,r4)
            tst     r5,r5
            bt      st_u0
            bra     st_u1
            mov.l   r4,@(20,r5)
st_u0:      add     #4,r0
            mov.l   r4,@(r0,r8)     ; 列が空になっていた: 古い側の端も隠した音に
            add     #-4,r0
st_u1:      mov.l   @(8,r11),r3
            mov.l   r3,@(r0,r8)
            mov.w   #0x254,r0       ; 今の音を選び直す: 鍵が最小 (同点は新しい方)、純正の 0x654e / 0x66c4 と同じ決め方。
            mov.l   @(r0,r8),r4     ; 隠した間に本体が今の音を止めると、0x66c4 は見えている列からしか選べず、空なら止めた音を指したまま残るので、
            mov     #0,r7           ; この種類の枠はいつも選び直す
            mov     #127,r5
            add     #1,r5
st_rloop:   tst     r4,r4
            bt      st_rend
            mov     #30,r0
            mov.b   @(r0,r4),r2
            cmp/gt  r2,r5
            bf      st_rn
            mov     r2,r5
            mov     r4,r7
st_rn:      bra     st_rloop
            mov.l   @(16,r4),r4
st_rend:    mov.w   #0x26c,r0
            mov.l   r7,@(r0,r8)
            bra     st_uloop
            add     #20,r11
st_ret:     mov.l   #NEED,r14       ; 0x7258 の戻り 0x741a: r0 = 残りの必要数、積んだレジスターを戻して rts
            mov.l   #STEAL_RET,r0
            jmp     @r0
            nop
            .pool
swtab:
'''


def build():
    src = SRC
    for k, v in dict(EFX_PARAM_FN=EFX_PARAM_FN, EFX_ADDR=EFX_ADDR, EFX_TYPE=EFX_TYPE, PM_DRUMS2=PM_DRUMS2, PM_DRUMS3=PM_DRUMS3,
                     PM_OTHER=PM_OTHER, PM_STORE=PM_STORE, PART_BASE_PTR=PART_BASE_PTR, PORT_SPAN=PORT_SPAN, TICKS=TICKS,
                     STEAL_FIRST=STEAL_FIRST, STEAL_BODY=STEAL_BODY, STEAL_RET=STEAL_RET, NEED=NEED, HIDE_RAM=HIDE_RAM, ORIG_TOP=ORIG_TOP,
                     CALLER_A=CALLER_A, CALLER_B=CALLER_B, BOTTOM_PTR=BOTTOM_PTR, CAND1=CAND1, CAND2=CAND2, CAND3=CAND3).items():
        src = src.replace('#' + k + '\n', '#%d\n' % v).replace('#' + k + ',', '#%d,' % v)
    code, labels = SA.assemble(ORG, src.replace('#SWTAB,', '#0,').replace('#ST_AFTER,', '#0,'))   # 1 回目でラベルの番地を知り、2 回目に入れる
    if labels['swtab'] % 4:                                                # 表は 4 の倍数の番地に (.align が使えないので nop で詰める)
        src = src.replace('\nswtab:', '\n            nop\nswtab:')
        code, labels = SA.assemble(ORG, src.replace('#SWTAB,', '#0,').replace('#ST_AFTER,', '#0,'))
    code, labels = SA.assemble(ORG, src.replace('#SWTAB,', '#%d,' % labels['swtab']).replace('#ST_AFTER,', '#%d,' % labels['st_after']))
    tab = b''.join(t.to_bytes(2, 'big') + b'\0\0' + m.to_bytes(4, 'big') for t, m in sorted(two_valued().items())) + bytes(8)
    assert labels['swtab'] - ORG == len(code) and labels['swtab'] % 4 == 0, (hex(labels['swtab']), len(code))
    code += tab
    assert ORG + len(code) <= LIMIT, hex(ORG + len(code))
    return code, labels


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, labels = build()
    assert all(b == 0xff for b in rd(ORG, len(code))), 'bugfix3 の領域が空いていない'
    assert rd(EFX_ENTRY_POOL, 4) == EFX_PARAM_FN.to_bytes(4, 'big')
    assert rd(PM_DISPATCH, len(PM_DISPATCH_OLD)) == PM_DISPATCH_OLD
    pm = bytes.fromhex('d101412b00090009') + labels['pmode'].to_bytes(4, 'big')   # mov.l @(0x21e69c),r1 ; jmp @r1 ; nop ; nop ; .long
    assert (PM_DISPATCH + 8) % 4 == 0
    assert rd(RST_EPI, len(RST_EPI_OLD)) == RST_EPI_OLD
    rst = bytes.fromhex('d001402b00090009') + labels['rstend'].to_bytes(4, 'big')   # mov.l @(0x20804c),r0 ; jmp @r0 ; nop ; nop ; .long rstend
    assert (RST_EPI + 8) % 4 == 0
    assert rd(TOP_INIT, 8) == ORIG_TOP.to_bytes(4, 'big') + (0x100059c).to_bytes(4, 'big')
    return [(ORG - BASE, code), (EFX_ENTRY_POOL - BASE, labels['efxsw'].to_bytes(4, 'big')), (PM_DISPATCH - BASE, pm), (RST_EPI - BASE, rst),
            (TOP_INIT - BASE, labels['stealtop'].to_bytes(4, 'big'))]


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
