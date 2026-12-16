#!/usr/bin/env python3
"""XG の表示メッセージ (Display Letter 06 00 00〜1F、Display Bitmap 07 00 00〜2F) を 8850 の液晶に出す (2026-10-22、ユーザー
「MU1000 には表示されている文字表示のコードを SC8850 でも表示できる様にして」)。

純正: XG の上位アドレス 06 / 07 は表 0x201998 の項目 3 (上位 03〜07) で、橋渡し (sc8850_xgbridge.py) の noresume へ行き、訳さずに捨てる。
直すこと: その項目をこの改造の dentry に向け、上位が 06 / 07 のときはバイトを覚え、メッセージの最後のバイト (次が F7) で GS の表示の DT1
(モデル 45: 10 00 00 = 題名欄の文字、10 01 00 = 16×16 の絵) を組んで、パネルの仮の入力 (キュー 4) に入れる。XG 維持の中継 (sc8850_xgkeep.py)
が XG のまま GS の処理へ渡す。ほかの上位 (03〜05) は橋渡しの noresume へ。
  文字: MU2000 の付表 1-7。32 字の欄に、受けた番地から書く。番地 0 から始まるメッセージは欄を空白にしてから書く。出すのは 0 から今回書いた最後まで
  絵: 16×16。XG は 1 B に横 7 画素 (bit 6 が左): Data1〜16 = 行 1〜16 の列 1〜7、Data17〜32 = 列 8〜14、Data33〜48 = 列 15〜16 (bit 6 / 5)。
      一部の画素だけ受けたときは、ほかは前のまま (覚えた 48 B を毎回全部組み直す)。
      GS (SC-55 と同じ、8850 のエミュで確かめた) は 1 B に 5 画素 (bit 4 が左): 16 B ずつ 4 組で列 1〜5 / 6〜10 / 11〜15 / 16 (bit 4)
バイトの処理は XG の振り分け 0x21d5d4 のループ (jsr @r13 の遅延スロットで mov.b @r14+,r4) から呼ばれる: r4 = データ、r14 = 次のバイト
(負なら F7 = このメッセージの最後)。返す r0 = 次のバイトの処理 (dstep)。

    local/venv/bin/python tools/custom/sc8850_xgdisp.py      (progpatch の行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_bugfix as BF  # noqa: E402
import sc8850_xgbridge as XB  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2da800, 0x2dac00            # 空きフラッシュ (bugfix2 0x2da000〜0x2da254 の後ろ、XG のドラムの NRPN 0x2dac00〜 の前)
RAM = 0x1007000                            # 作業 RAM (0x1004d34〜0x1013740 はファームが使わない): +0 文字 32 B、+0x20 絵 48 B、+0x50 今回の文字の数、
                                           #   +0x60 組み立て (最大 74 B)、+0xb0 包みの並び (最大 25 x 4 B)。0154 までは 0x1012000 で、XG のドラムの拡張表
                                           #   (0x1010c00〜0x1012c00) と xgnrpn の作業 RAM に重なっていた (不具合 #44、Build 0155 で移した)
ENTRY = BF.XG_HI_TABLE + 12 * 3 + 8        # 上位 03〜07 の項目の処理

SRC = '''
; ===== dentry: 上位 03〜07 のメッセージの最初のバイト =====
dentry:     mov.l   #XG_HI,r1
            mov.b   @r1,r0
            cmp/eq  #6,r0
            bt      d_new
            cmp/eq  #7,r0
            bt      d_step
            mov.l   #NEXT,r0                ; 03〜05: 橋渡しへ
            jmp     @r0
            nop
d_new:      mov.l   #RAM,r1                 ; 文字: 今回の数を 0 に。番地 0 から始まるなら欄を空白に
            mov     #0,r2
            mov     #0x50,r0
            mov.b   r2,@(r0,r1)
            mov.l   #XG_CAA,r2
            mov.w   @r2,r0
            tst     #0x7f,r0
            bf      d_step
            mov     #32,r0
            mov     #32,r2
d_clr:      mov.b   r0,@r1
            dt      r2
            bf/s    d_clr
            add     #1,r1
; ===== dstep: 1 バイト (r4 = データ、r14 = 次のバイト) =====
dstep:
d_step:     sts.l   pr,@-r15
            mov.l   #XG_CAA,r1
            mov.w   @r1,r0
            extu.w  r0,r2
            add     #1,r0
            mov.w   r0,@r1                  ; 番地 +1 (下位は 7F を超えない)
            mov.l   #RAM,r3
            mov.l   #XG_HI,r1
            mov.b   @r1,r0
            cmp/eq  #6,r0
            bf      d_bmp
            mov     r2,r0                   ; --- 文字 ---
            mov     #32,r1
            cmp/hs  r1,r0
            bt      d_end
            mov     r4,r1
            mov.b   r1,@(r0,r3)
            add     #1,r0
            mov     r0,r1                   ; 書いた番地 + 1
            mov     #0x50,r0
            mov.b   @(r0,r3),r0
            extu.b  r0,r0
            cmp/hs  r1,r0
            bt      d_end
            mov     #0x50,r0
            bra     d_end
            mov.b   r1,@(r0,r3)
d_bmp:      mov     r2,r0                   ; --- 絵 ---
            mov     #48,r1
            cmp/hs  r1,r0
            bt      d_end
            add     #0x20,r0
            mov     r4,r1
            mov.b   r1,@(r0,r3)
d_end:      mov.b   @r14,r0
            cmp/pz  r0
            bt      d_ret                   ; まだ続く
            mov.l   #XG_HI,r1
            mov.b   @r1,r0
            cmp/eq  #6,r0
            bf      d_pbmp
            bsr     post_text
            nop
            bra     d_ret
            nop
d_pbmp:     bsr     post_bmp
            nop
d_ret:      lds.l   @r15+,pr
            mov.l   #DSTEP,r0
            rts
            nop
            .pool
; ===== post_text: 45 10 00 00 + 文字 (今回の数) =====
post_text:  sts.l   pr,@-r15
            mov.l   #RAM,r3
            mov     #0x50,r0
            mov.b   @(r0,r3),r0
            extu.b  r0,r6                   ; 字数
            tst     r6,r6
            bt      pt_ret
            mov     #0x60,r0
            add     r3,r0
            mov     r0,r5                   ; 組み立ての先
            mov     #8,r0
            add     r0,r5                   ; ヘッダー 8 B のあと
            mov     r3,r1
            mov     r6,r2
pt_cp:      mov.b   @r1+,r0
            mov.b   r0,@r5
            dt      r2
            bf/s    pt_cp
            add     #1,r5
            mov     #0,r5                   ; 番地 10 00 00
            bsr     send45
            nop
pt_ret:     lds.l   @r15+,pr
            rts
            nop
; ===== post_bmp: XG の 48 B → GS の 64 B、45 10 01 00 =====
post_bmp:   sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   #RAM,r3
            mov     #0x68,r7
            add     r3,r7                   ; GS のデータの先 (組み立て +8)
            mov     #0x20,r8
            add     r3,r8                   ; XG の絵
            mov     #0,r9                   ; 行
pb_row:     mov     r9,r0
            mov.b   @(r0,r8),r1             ; 列 1〜7
            extu.b  r1,r1
            shll8   r1
            shll    r1                      ; bit 6 → bit 15
            add     #16,r0
            mov.b   @(r0,r8),r2             ; 列 8〜14
            extu.b  r2,r2
            shll2   r2                      ; bit 6 → bit 8 (列 8)
            or      r2,r1
            mov     r9,r0
            add     #32,r0
            mov.b   @(r0,r8),r2             ; 列 15〜16 (bit 6 / 5)
            extu.b  r2,r2
            shlr2   r2
            shlr2   r2
            shlr    r2                      ; bit 6 → bit 1
            mov     #3,r0
            and     r0,r2
            or      r2,r1                   ; r1 = 16 列 (bit 15 が列 1)
            mov     r1,r2
            shlr8   r2
            shlr2   r2
            shlr    r2                      ; 列 1〜5 → bit 4〜0
            mov     #31,r0
            and     r0,r2
            mov     r9,r0
            mov.b   r2,@(r0,r7)
            mov     r1,r2
            shlr2   r2
            shlr2   r2
            shlr2   r2                      ; 列 6〜10 → bit 4〜0
            mov     #31,r0
            and     r0,r2
            mov     r9,r0
            add     #16,r0
            mov.b   r2,@(r0,r7)
            mov     r1,r2
            shlr    r2                      ; 列 11〜15 → bit 4〜0
            mov     #31,r0
            and     r0,r2
            mov     r9,r0
            add     #32,r0
            mov.b   r2,@(r0,r7)
            mov     r1,r2
            shll2   r2
            shll2   r2                      ; 列 16 (bit 0) → bit 4
            mov     #16,r0
            and     r0,r2
            mov     r9,r0
            add     #48,r0
            mov.b   r2,@(r0,r7)
            add     #1,r9
            mov     #16,r0
            cmp/hs  r0,r9
            bf      pb_row
            mov     #64,r6
            mov     #1,r5                   ; 番地 10 01 00
            bsr     send45
            nop
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
; ===== send45: F0 41 dev 45 12 10 r5 00 [データ r6 B は組み立て +8 に] sum F7 を作ってキュー 4 へ =====
send45:     sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   #RAM,r8
            mov     #0x60,r0
            add     r0,r8                   ; r8 = 組み立て
            mov     r6,r10                  ; データの数
            mov     #-16,r0
            mov.b   r0,@r8
            mov     #0x41,r0
            mov.b   r0,@(1,r8)
            mov     #0x45,r0
            mov.b   r0,@(3,r8)
            mov     #0x12,r0
            mov.b   r0,@(4,r8)
            mov     #0x10,r0
            mov.b   r0,@(5,r8)
            mov     r5,r0
            mov.b   r0,@(6,r8)
            mov     #0,r0
            mov.b   r0,@(7,r8)
            mov     #0x10,r3
            add     r5,r3                   ; 和
            mov     r8,r1
            add     #8,r1
            mov     r10,r2
s_sum:      mov.b   @r1+,r0
            extu.b  r0,r0
            dt      r2
            bf/s    s_sum
            add     r0,r3
            neg     r3,r0
            and     #0x7f,r0
            mov.b   r0,@r1
            mov     #-9,r0
            mov.b   r0,@(1,r1)
            mov.l   #DEVID,r0
            jsr     @r0
            nop
            mov.b   r0,@(2,r8)
            mov     r8,r4                   ; 解析: (メッセージ, 長さ, 包みの並び, 0) → 包みの数
            mov     r10,r5
            add     #10,r5
            mov.l   #RAM,r6
            mov     #0x7f,r0
            add     #0x31,r0                ; +0xb0
            add     r0,r6
            mov     r6,r9
            mov.l   #PARSE,r0
            jsr     @r0
            mov     #0,r7
            exts.w  r0,r10
s_loop:     cmp/pl  r10
            bf      s_done
            mov.l   @r9+,r4
            mov     #4,r5
            mov.l   #QPOST,r0
            jsr     @r0
            nop
            bra     s_loop
            add     #-1,r10
s_done:     mov.l   #FLAGOBJ,r4
            mov.w   #FLAGBIT,r5
            mov.l   #SETFLAG,r0
            jsr     @r0
            nop
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
'''


def build():
    names = dict(XG_HI=XB.XG_HI, XG_CAA=XB.XG_CAA, RAM=RAM, NEXT=XB.build()[1]['noresume'], DEVID=XB.DEVID, PARSE=XB.PARSE, QPOST=XB.QPOST,
                 FLAGOBJ=XB.FLAGOBJ, FLAGBIT=XB.FLAGBIT, SETFLAG=XB.SETFLAG)
    def asm(dstep):
        src = SRC
        for k, v in sorted(dict(names, DSTEP=dstep).items(), key=lambda kv: -len(kv[0])):
            src = src.replace('#' + k, '#%d' % v)
        return SA.assemble(ORG, src)
    _, lab = asm(0x7fff0000)                # 1 回目は仮の値で dstep の番地を出す (長さは同じ)
    return asm(lab['dstep'])


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, lab = build()
    assert ORG + len(code) <= LIMIT, hex(ORG + len(code))
    assert all(b == 0xff for b in rd(ORG, LIMIT - ORG))
    assert lab['dentry'] == ORG
    return [(ORG - BASE, code), (ENTRY - BASE, ORG.to_bytes(4, 'big'))]


if __name__ == '__main__':
    print('\n'.join(f'progpatch {o:x} ' + ' '.join(f'{b:02x}' for b in d) for o, d in image_patches()))
