#!/usr/bin/env python3
"""確定した不具合の修正の第 4 束 (2026-12-16、Build 0156、docs/不具合候補.md)。

#43  XG の Part Mode (08 nn 07) を DRUMS1 / DRUMS2 (と、#39 の修正の前は DRUM) にすると、付け替え先のドラム・セットアップの中身が
     キットの初期値に戻る (同じセットアップを使うほかのパートのドラムの編集まで消える。実機・エミュで確定 2026-12-16)。
     MU1000 (XG の本家) は Part Mode ではセットアップの編集を保ち、キットの PC (同じ PC でも) を送ったときだけ初期値に戻す
     (local/analysis/bugcheck/b43_mu.py、SD-90 経由で同時に録って確かめた 2026-12-16)。
     原因: Part Mode の処理の最後 (0x21e82c) が呼ぶドラム・セット選択の後処理 0x209f42 → 0x20652c が、セットアップへキットの値を写す
     (ふつうのキットは 0x2066a4 の jsr 0x2db000 = resetfast の速い写し、r1 = セットアップ、r2 = キットのデータ、r0 = 0x50c バイト。
     キット 64 / 65 の道 0x2065a6 は別で、触らない)。8850 のセットアップはキットの値を絶対値で持つので、キットが違えば写さないと音が変わる。
     修正: 0x21e82c の呼び先 (定数 0x21e8fc、ここだけが読む) を pmwrap に替え、Part Mode から来た間だけ旗を立てる。写しの呼び先
     (定数 0x206728、ここだけが読む) を cpstub に替え、セットアップごとに最後に写したキットのデータの番地 (r2) を控え、
     旗が立っていてキットが同じなら写さない (Part Mode の処理は、同じセットアップを使うパートがあればそのキットの番号を写してくるので、
     共有するときはふつう同じキット)。旗がないとき (PC・GS の経路・リセット) は純正どおりいつも写す。
#27  ドラム・パートでドラム・セットを選び直す (同じセットの PC、Use For Rhythm Part を同じ値で書く) と、0x209f7e が Assign Mode (40 1x 14)
     を音色の旗から 0 か 1 に決め直す。User Settings の LOAD・Startup = User・本体のバルク・ダンプの送り返しは、Assign Mode を戻したあとに
     同じセットを選び直すので、保存した値に戻らない (実機で確定 2026-10-05 / 10-07)。
     修正: 0x209f7a の 0x20652c の呼び出し (定数 0x209fe8、ここだけが読む) を astub に替え、パートごとに前に選んだキットの番号 (+0x39d) を控える。
     前と同じキットなら、0x20652c から戻ったあと Assign Mode の決め直し (0x209f7e〜0x20a012) を飛ばして 0x20a014 へ戻る。
     キットが変わったとき、そのパートで初めてのとき、リセットの間 (GS リセット・XG On・GM On の本体 0x207f88 の中) は純正どおり決め直す。
     リセットの入口 0x207f88 を resetin へ飛ばし、本体をサブルーチンとして呼んで、その間だけ「リセット中」の旗を立て、入口で控えを消す。

    local/venv/bin/python tools/custom/sc8850_bugfix4.py         (xptrace の progpatch の行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_resetfast as RSF  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2d4800, 0x2d5000                 # 空きフラッシュ (bugfix3 0x2d4000〜0x2d4800 の後ろ、usbfast 0x2d5000〜 の前)
RAM = 0x1007400                                 # 作業 RAM (xgdisp 0x1007000〜、xgnrpn 0x1007200〜 の後ろ。0x1005000〜0x100efff はどの改造も使わない)
PMFLAG, INRESET, SSH, ASH = RAM, RAM + 1, RAM + 0x10, RAM + 0x40   # Part Mode の中 / リセットの中 / セットアップ 0〜7 のキット (4 B ずつ) / パート 0〜63 の (キット + 1)
NPARTS = 64

PM_CALL_POOL, PM_CALL_OLD = 0x21e8fc, 0x209f42     # 0x21e82c: mov.l @(0x21e8fc),r2 ; jsr @r2 ; mov.l @r14,r4
CP_POOL, CP_STOCK, COPY_FN = 0x206728, 0x840, RSF.ORG   # 純正は内蔵 ROM のバイト写し 0x840、resetfast が速い写し (ORG) に替える。0x20669c: mov.l @(0x206728),r3 … jsr @r3 (r0 = 0x50c、r1 = セットアップ、r2 = キットのデータ、r10 = セットアップの番号 0〜7)
AS_POOL, AS_OLD = 0x209fe8, 0x20652c               # 0x209f70: mov.l @(0x209fe8),r3 … jsr @r3 ; mov r14,r4
AS_SKIP = 0x20a014                                 # Assign Mode の書き込みの後
RST_ENTRY = 0x207f88                               # GS リセットの本体の入口: r14〜r9 を積む 6 語 → 0x207f94 (mov.l r8,@-r15 ; sts.l pr,@-r15)
RST_ENTRY_OLD = bytes.fromhex('2fe62fd62fc62fb62fa62f96')
RST_BODY = 0x207f94
PART_BASE_PTR = 0x1052850

SRC = r'''
; ===== pmwrap (#43): Part Mode の処理 (0x21e82c) からの 0x209f42 の呼び出しの間だけ旗を立てる =====
pmwrap:     sts.l   pr,@-r15
            mov.l   #PMFLAG,r1
            mov     #1,r2
            mov.b   r2,@r1
            mov.l   #PM_CALL_OLD,r1
            jsr     @r1             ; r4 = パートはそのまま
            nop
            mov.l   #PMFLAG,r1
            mov     #0,r2
            mov.b   r2,@r1          ; r0 (戻り値) は触らない
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ===== cpstub (#43): キットの値をセットアップへ写す 0x2db000 の呼び出しの代わり。r0 = 長さ、r1 = セットアップ、r2 = キットのデータ、r10 = セットアップの番号 0〜7 =====
cpstub:     mov.l   r3,@-r15
            mov.l   r4,@-r15
            mov.l   #SSH,r3
            mov     r10,r4
            shll2   r4
            add     r4,r3           ; r3 = セットアップの控え
            mov.l   #PMFLAG,r4
            mov.b   @r4,r4
            tst     r4,r4
            bt      cp_copy         ; Part Mode からでなければいつも写す
            mov.l   @r3,r4
            cmp/eq  r2,r4
            bt      cp_skip         ; 同じキットが入っている: 写さない (編集を保つ)
cp_copy:    mov.l   r2,@r3
            mov.l   @r15+,r4
            mov.l   @r15+,r3
            mov.l   #COPY_FN,r3     ; 純正と同じく r3 = 呼び先で飛ぶ (pr はそのまま)
            jmp     @r3
            nop
cp_skip:    mov.l   @r15+,r4
            rts
            mov.l   @r15+,r3
            .pool
; ===== astub (#27): 0x209f7a の 0x20652c の呼び出しの代わり。r4 = パート、r5 = セットアップ、r6、r7 = キットの番号 (+0x39d、mov.b) =====
astub:      sts.l   pr,@-r15
            mov.l   #PART_BASE_PTR,r1   ; パートの番号 = (構造体 − 先頭) / 0x450
            mov.l   @r1,r1
            mov     r4,r2
            sub     r1,r2
            mov.w   #0x450,r1
            mov     #0,r3
as_div:     cmp/hs  r1,r2
            bf      as_idx
            sub     r1,r2
            bra     as_div
            add     #1,r3
as_idx:     mov     #NPARTS,r1
            cmp/hs  r1,r3
            bt      as_new          ; 範囲の外: 純正どおり (控えない)
            mov.l   #ASH,r1
            add     r3,r1           ; r1 = このパートの控え
            mov     r7,r2
            extu.b  r2,r2
            add     #1,r2           ; キット + 1 (0 = 控えなし)
            mov.b   @r1,r3
            extu.b  r3,r3
            mov.b   r2,@r1          ; 今のキットを控える
            extu.b  r2,r2
            mov.l   #INRESET,r1
            mov.b   @r1,r1
            tst     r1,r1
            bf      as_new          ; リセットの中: 純正どおり決め直す
            tst     r3,r3
            bt      as_new          ; 初めて
            cmp/eq  r2,r3
            bf      as_new          ; キットが変わった
            mov     #1,r3
            bra     as_call
            nop
as_new:     mov     #0,r3
as_call:    mov.l   r3,@-r15
            mov.l   #AS_OLD,r1
            jsr     @r1             ; r4〜r7 はそのまま
            nop
            mov.l   @r15+,r1
            lds.l   @r15+,pr
            tst     r1,r1
            bt      as_ret
            mov.l   #AS_SKIP,r1     ; 同じキットの選び直し: Assign Mode を決め直さずに 0x20a014 へ
            lds     r1,pr
as_ret:     rts
            nop
            .pool
; ===== resetin (#27 / #43): GS リセットの本体 0x207f88 の入口の代わり。控えを消し、本体をサブルーチンとして呼ぶ間だけ「リセット中」 =====
resetin:    sts.l   pr,@-r15        ; 呼び手への戻り先
            mov.l   #INRESET,r1
            mov.b   @r1,r2
            mov.l   r2,@-r15        ; 入れ子に備えて前の値を控える
            mov     #1,r2
            mov.b   r2,@r1
            mov.l   #SSH,r1         ; セットアップの控え (8 × 4 B) とパートの控え (64 B) を消す
            mov     #0,r2
            mov     #28,r3          ; SSH〜ASH + 64 は RAM + 0x10〜0x80 = 28 語
rs_clr:     mov.l   r2,@r1
            dt      r3
            bf/s    rs_clr
            add     #4,r1
            mov.l   r14,@-r15       ; 純正の入口の 6 語 (r14〜r9 を積む)
            mov.l   r13,@-r15
            mov.l   r12,@-r15
            mov.l   r11,@-r15
            mov.l   r10,@-r15
            mov.l   r9,@-r15
            mov.l   #RST_BODY,r1    ; 0x207f94: r8 と pr を積んで本体へ。戻り (rstend) は pr = ここの次へ戻る
            jsr     @r1
            nop
            mov.l   @r15+,r2        ; r0 (戻り値) は触らない
            mov.l   #INRESET,r1
            mov.b   r2,@r1
            lds.l   @r15+,pr
            rts
            nop
            .pool
'''


def build():
    src = SRC
    for k, v in dict(PMFLAG=PMFLAG, INRESET=INRESET, SSH=SSH, ASH=ASH, NPARTS=NPARTS, PM_CALL_OLD=PM_CALL_OLD,
                     COPY_FN=COPY_FN, AS_OLD=AS_OLD, AS_SKIP=AS_SKIP, RST_BODY=RST_BODY, PART_BASE_PTR=PART_BASE_PTR).items():
        src = src.replace('#' + k + '\n', '#%d\n' % v).replace('#' + k + ',', '#%d,' % v)
    code, labels = SA.assemble(ORG, src)
    assert ORG + len(code) <= LIMIT, hex(ORG + len(code))
    assert ASH + NPARTS <= RAM + 0x80
    return code, labels


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, labels = build()
    assert all(b == 0xff for b in rd(ORG, len(code))), 'bugfix4 の領域が空いていない'
    assert rd(PM_CALL_POOL, 4) == PM_CALL_OLD.to_bytes(4, 'big')
    assert rd(CP_POOL, 4) == CP_STOCK.to_bytes(4, 'big') and RSF.ORG == 0x2db000
    assert rd(AS_POOL, 4) == AS_OLD.to_bytes(4, 'big')
    assert rd(RST_ENTRY, len(RST_ENTRY_OLD)) == RST_ENTRY_OLD
    rst = bytes.fromhex('d001402b00090009') + labels['resetin'].to_bytes(4, 'big')   # mov.l @(0x207f90),r0 ; jmp @r0 ; nop ; nop ; .long resetin
    assert (RST_ENTRY + 8) % 4 == 0 and len(rst) == len(RST_ENTRY_OLD)
    return [(ORG - BASE, code), (PM_CALL_POOL - BASE, labels['pmwrap'].to_bytes(4, 'big')),
            (CP_POOL - BASE, labels['cpstub'].to_bytes(4, 'big')), (AS_POOL - BASE, labels['astub'].to_bytes(4, 'big')), (RST_ENTRY - BASE, rst)]


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
