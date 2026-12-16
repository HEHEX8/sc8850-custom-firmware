#!/usr/bin/env python3
"""XG モードで、XG だけのドラムの NRPN (14 rr Cutoff、15 rr Resonance、16 rr Attack、17 rr Decay、19 rr Pitch Fine) を効かせる (2026-10-23)。

純正: NRPN の処理 0x208a28 (メッセージの種類の表 0x2013c4 から) は、ドラムの番号 18 / 1A / 1C / 1D / 1E / 1F (GS と共通) だけを扱い、
ほかは何もしない。XG の SysEx のドラムの設定 3n rr 0B〜0F / 01 は 8850 の XG モードでも効く (docs/XGモードのパラメーター.md)。
直すこと: 表 0x2013c4 をこの改造の入口に向け、XG モードで番号が 14〜17 / 19 のときは、チャンネルのパートのうち Rcv NRPN (+0x39e bit 7)・
Rcv (bit 3) が ON のドラムのパート (+0x0e bit 5、+0x0e & 0x1f ≠ 31。純正の 1A の処理と同じ判定) ごとに、ドラム・セットアップの番号
n = (パート +0x14 の番地 − *0x1052844) / 0x50c を出し、XG の SysEx F0 43 10 4C 3n rr pp vv F7 を組んでパネルの仮の入力 (キュー 4) に入れる。
番号 → pp: 14 → 0B (Cutoff)、15 → 0C (Resonance)、16 → 0D (Attack)、17 → 0E と 0F (Decay 1 / 2)、19 → 01 (Pitch Fine)。値は NRPN も SysEx も 64 が中心の相対値。
Attack / Decay の向き (XG の値は速さ) は、SysEx を受ける側 (sc8850_xgextra.py の 3n rr 0D〜0F) で直した (0137 から。0136 はこちらで 128 − 値 にしていた)。
パートの NRPN 01 20 / 01 21 / 01 66 (Cutoff / Resonance / Release) は、CC74 / CC71 / CC72 と同じ換算の表 (sc8850_xgvar.py) で値を直してから純正へ。
ほかの番号とパートの NRPN は純正のまま。NRPN の値・番号・鍵は 0x10528d8 の +3 / +4 / +5 (0x209ec4 が返す番地、純正もここを読む)。

    local/venv/bin/python tools/custom/sc8850_xgnrpn.py      (progpatch の行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_xgbridge as XB  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2dac00, 0x2db000            # 空きフラッシュ (表示の改造 sc8850_xgdisp.py 0x2da800〜0x2dac00 の後ろ、resetfast 0x2db000〜 の前)
RAM = 0x1007200                            # 作業 RAM: +0 組み立て (9 B)、+0x10 包みの並び (3 x 4 B)。0154 までは 0x1012100 で、XG のドラムの拡張表
                                           # (0x1010c00〜0x1012c00) に重なっていた (不具合 #44、Build 0155 で移した)
POOL, OLD = 0x2013c4, 0x208a28             # メッセージの種類の表の NRPN の項目、純正の処理
MSG, SETUPS = 0x10528d8, 0x1052844         # NRPN の値 / 番号 / 鍵 (+3 / +4 / +5)、ドラム・セットアップの表の基点の番地

SRC = '''
; ===== NRPN (表 0x2013c4 から): r4 = チャンネルのパートの並び =====
nrpn:       mov.l   #XGFLAG,r1
            mov.w   @r1,r0
            tst     r0,r0
            bt      to_old                  ; GS: 純正
            mov.l   #MSG,r1
            mov.b   @(4,r1),r0
            extu.b  r0,r0
            cmp/eq  #1,r0
            bt      part
            mov     #0x0b,r2
            cmp/eq  #0x14,r0
            bt      go
            mov     #0x0c,r2
            cmp/eq  #0x15,r0
            bt      go
            mov     #0x0d,r2
            cmp/eq  #0x16,r0
            bt      go
            mov     #0x0e,r2
            cmp/eq  #0x17,r0
            bt      go
            mov     #0x01,r2
            cmp/eq  #0x19,r0
            bt      go
to_old:     mov.l   #OLD,r0
            jmp     @r0
            nop
; ---- パートの NRPN 01 20 / 21 / 66: CC74 / CC71 / CC72 と同じ換算の表で値を直してから純正へ (MU1000 に合わせた効き方、sc8850_xgvar.py) ----
part:       mov.b   @(5,r1),r0
            extu.b  r0,r0
            mov.l   #L74,r2
            cmp/eq  #0x20,r0
            bt      p_lut
            mov.l   #L71,r2
            cmp/eq  #0x21,r0
            bt      p_lut
            mov.l   #L72,r2
            cmp/eq  #0x66,r0
            bf      to_old
p_lut:      mov.b   @(3,r1),r0
            extu.b  r0,r0
            mov.b   @(r0,r2),r0
            bra     to_old
            mov.b   r0,@(3,r1)
go:         sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov     r2,r9                   ; r9 = XG の番地の下位 (pp)
            mov.l   @r4,r8                  ; r8 = パート
g_loop:     tst     r8,r8
            bt      g_done
            mov.l   #0x39e,r0
            mov.b   @(r0,r8),r0
            tst     #0x80,r0
            bt      g_next                  ; Rcv NRPN OFF
            tst     #0x08,r0
            bt      g_next
            mov.b   @(14,r8),r0
            tst     #0x20,r0
            bt      g_next                  ; ドラムでない
            and     #0x1f,r0
            cmp/eq  #31,r0
            bt      g_next
            mov.l   @(20,r8),r0             ; ドラム・セットアップの表
            mov.l   #SETUPS,r1
            mov.l   @r1,r1
            sub     r1,r0
            mov.l   #0x50c,r1
            mov     #0,r10
g_div:      cmp/hs  r1,r0
            bf      g_n
            sub     r1,r0
            bra     g_div
            add     #1,r10
g_n:        mov     r10,r0
            mov     #8,r1
            cmp/hs  r1,r0
            bt      g_next                  ; 0〜7 だけ (XG の 30〜37)
            mov     r9,r5
            bsr     post
            mov     r10,r4
            mov     r9,r0
            cmp/eq  #0x0e,r0
            bf      g_next
            mov     #0x0f,r5                ; Decay は Decay 1 と 2 の両方
            bsr     post
            mov     r10,r4
g_next:     mov.l   #0x25c,r0
            bra     g_loop
            mov.l   @(r0,r8),r8
g_done:     mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ===== post: F0 43 10 4C 3n rr pp vv F7 (r4 = n、r5 = pp、rr / vv は MSG の +5 / +3) をキュー 4 へ =====
post:       sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   #RAM,r8
            mov     #-16,r0
            mov.b   r0,@r8
            mov     #0x43,r0
            mov.b   r0,@(1,r8)
            mov     #0x10,r0
            mov.b   r0,@(2,r8)
            mov     #0x4c,r0
            mov.b   r0,@(3,r8)
            mov     r4,r0
            add     #0x30,r0
            mov.b   r0,@(4,r8)
            mov.l   #MSG,r1
            mov.b   @(5,r1),r0
            mov.b   r0,@(5,r8)
            mov     r5,r0
            mov.b   r0,@(6,r8)
            mov.b   @(3,r1),r0
            extu.b  r0,r2
            mov     r2,r0
            mov.b   r0,@(7,r8)
            mov     #-9,r0
            mov.b   r0,@(8,r8)
            mov     r8,r4                   ; 解析: (メッセージ, 長さ, 包みの並び, 0) → 包みの数
            mov     #9,r5
            mov     #0x10,r6
            add     r8,r6
            mov     r6,r9
            mov.l   #PARSE,r0
            jsr     @r0
            mov     #0,r7
            exts.w  r0,r8
p_loop:     cmp/pl  r8
            bf      p_done
            mov.l   @r9+,r4
            mov     #4,r5
            mov.l   #QPOST,r0
            jsr     @r0
            nop
            bra     p_loop
            add     #-1,r8
p_done:     mov.l   #FLAGOBJ,r4
            mov.w   #FLAGBIT,r5
            mov.l   #SETFLAG,r0
            jsr     @r0
            nop
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
'''


def build():
    import sc8850_xgvar as XV
    lut = XV.ORG3 + 0x80
    names = dict(L71=lut, L74=lut + 128, L72=XV.L72_AT, XGFLAG=XB.XGFLAG, MSG=MSG, SETUPS=SETUPS, OLD=OLD, RAM=RAM, PARSE=XB.PARSE, QPOST=XB.QPOST, FLAGOBJ=XB.FLAGOBJ,
                 FLAGBIT=XB.FLAGBIT, SETFLAG=XB.SETFLAG)
    src = SRC
    for k, v in sorted(names.items(), key=lambda kv: -len(kv[0])):
        src = src.replace('#' + k, '#%d' % v)
    return SA.assemble(ORG, src)


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, lab = build()
    assert ORG + len(code) <= LIMIT, hex(ORG + len(code))
    assert all(b == 0xff for b in rd(ORG, LIMIT - ORG))
    assert rd(POOL, 4) == OLD.to_bytes(4, 'big'), rd(POOL, 4).hex()
    return [(ORG - BASE, code), (POOL - BASE, lab['nrpn'].to_bytes(4, 'big'))]


if __name__ == '__main__':
    print('\n'.join(f'progpatch {o:x} ' + ' '.join(f'{b:02x}' for b in d) for o, d in image_patches()))
