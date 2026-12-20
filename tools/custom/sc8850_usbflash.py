#!/usr/bin/env python3
"""USB 越しのプログラム・フラッシュの更新 (改造ファーム): 表示の SysEx で DRAM に置いたデータから、変わる 64 KiB のブロック
だけを消して書く。ブート ROM の DIN のアップデーター (31250 ボーで 1 MiB 全体に約 10 分、tools/custom/sc8850_make_updater.py)
の代わり。ブート ROM のアップデーター (電源投入時に [F2][EDIT][EXIT][MUTE]) は、何かあったときの戻り道として
残る: SH7016 の内蔵 ROM にあり、フラッシュに依らない。

メッセージ: モデル 0x45 (表示、tools/custom/sc8850_bitmapfx.py と同じ) への Roland DT1、番地 30 cc 00、装置 ID は何でもよい。
bitmapfx のつなぎ (stub) が番地 30 xx xx を ENTRY へ渡す (r4 = F0 からのメッセージ)。データ・バイトは 7 ビット。「n セプテット」は
上位のセプテットから送る数。ペイロードはブート ROM のアップデーターと同じく詰める (次の 7 バイトのビット 7 を
1 バイトに、バイト k はビット k、その後に 7 バイトの下位 7 ビット)。
  30 00 00 [dev]             BEGIN: 置いたものを忘れる。dev 1 = データ ROM (R01561945、2 MiB、バス 0xd00000、32 ブロック) に書く
                             (2026-10-21、第 108 回)。無い / 0 ならプログラム ROM。STORE の番地と COMMIT はこの先を使う。
                             データ ROM の WP# は PE8 (プログラム ROM は PE9)。PE8 を上げずに書くと、命令は通っても中身は変わらない (実機)
  30 01 00 off(3) payload    STORE: フラッシュのずれ off (0-0xFFFFF、偶数、数も偶数、64 KiB のブロックを
                             またがない) へのペイロードのバイト。DRAM の STAGE..STAGE_END にレコード (ずれ, 数, バイト) として置く。返事なし。
  30 02 00                   STATUS: 返事 30 7F 02 version error count(3) sum(5) used(3)
  30 03 00 blk               HASH: 返事 30 7F 03 blk + 16 x hash(5)、ブロック blk の 4 KiB のページごとに 1 つ (0-15 プログラム ROM、
                             32-63 データ ROM のブロック 0-31): s1 = ページの
                             2048 個のビッグ・エンディアンの語の和、s2 = 語ごとの後の s1 の和、hash = (s2 << 16 | s1 & 0xFFFF)
                             mod 2^32 (sc8850_usbflash_send.page_hash)
  30 0C 00 [x]                LSPDUMP: LSP のホストの空間 0x000-0x1ff をホストの口から DRAM 0x1064000 へ読む (long)。ペイロードの
                             バイトがあれば、ホストの番地 0 を 512 回読む (1 回の読みは準備のビットを待つ、約 1 標本)。返事
                             30 7F 0C。PEEK で読み戻す (tools/firmware/sc8850_lspdump.py)。第 85 回。
  30 0D 00 (addr(2) word(4))... LSPWRITE: LSP のホストの語を、純正のファームと同じやり方で書く (番地 0x3fff: その
                             語は代わりに設定のレジスター 0x5c0006 へ行く。例えば 0x1021 止め、0x0001 / 0x1001 動かす)。返事 30 7F 0D。
  30 0E 00 / 30 0F 00        METER / COUNTS: tools/custom/sc8850_meterout.py へ渡す (パートのレベル、入力の止まりの数)。第 93 回。
  30 11 00 [v]               MAPSET: tools/custom/sc8850_mapcap.py へ渡す (ALL の INST MAP を v = 1〜4 に、返事 30 7F 11 m)。第 117 回
  30 04 00 count(3) sum(5)   COMMIT: 数と和 (全レコードのずれとバイトの 32 ビットの和) が置いたものと
                             合い、エラーがなければフラッシュを書いて再起動する。そうでなければ STATUS を返す (エラー 0x10)
エラー (最初のものが BEGIN まで残る): 1 STORE が短すぎる、2 ずれか数が奇数 / 範囲外、またはブロックをまたぐ、
3 置き場が満杯、0x10 COMMIT の不一致。返事は DT1 F0 41 10 45 12 30 7F cc ... sum F7 として MIDI の構文解析
0x258b50 と出力のキュー 2 を通って出る (tools/custom/sc8850_bugfix2.py の #29 の直しと同じ): 実機では USB の Part A に。

COMMIT は、割り込みを止め DMAC を止めて行う: 書き込み係 (RAM_SRC) を DRAM の RAMCODE へ写し、そこから動かす
(消し・書きの間はフラッシュを読めない)。レコードのあるブロックごとに: ブロックを BUF へ写し、レコードを当て、
フラッシュと違えば鍵のビットを消してブロックを消し (どちらもフラッシュの WP# の足、ポート E
ビット 9 を、ブート ROM が 0x1df8 でするように上げて)、FFFF でない語をすべて書き (0x40、語、状態の見張り、0xFF)、読み
戻す。最大 3 回試す。その後 16 ブロック全ての鍵のビットを置き直し (ブート ROM の 0x1d4c)、(2026-10-18 から)
書き込み係はブート ROM 自身の液晶の手順で "* Update complete! *" / "Turn the power off and on again." を出して止まる:
ウォッチドッグのリセットは INT0 で USB サブ MCU をローダーへ送るだけで (本当のリセットではない)、その後は USB が 10 回に 3-4 回失敗する
(local/builds/build75/README.md)。それより前は、ウォッチドッグでチップをリセットしていた (TCSR のウォッチドッグのモード、RSTCSR RSTE)。命令の手順はブート ROM のもの (0x1e2e 消し、0x1f08 鍵の解除、
0x1e9c 鍵かけ、0x1f66 語の書き)。動いているファームでは CCR = 0 (キャッシュなし) で、PE9 は出力 (エミュ)。

DRAM (純正のファームとどのモジュールでも空き: 0x1063a6c より上、ビットマップのキャッシュ 0x1078000 より下。RAMCODE はその上):
VARS 0x1063e00 (印、数、書きのポインター、和、エラー、+20 書き込む先 0 / 1、+24 その WP# のビット)、REPLY 0x1063e40、構文解析の項 0x1063f00、書き込み係のスタックは 0x1063c00 より下、STAGE
0x1064000-0x1078000 (レコードの 80 KiB)、RAMCODE 0x1079000、BUF 0x1020000 (64 KiB、COMMIT の間だけ: そのときは何も動かない)。

    local/venv/bin/python tools/custom/sc8850_usbflash.py      (progpatch の行を出す)
ホストの側は tools/firmware/sc8850_usbflash_send.py。
"""
import os
import re
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG = 0x2dc000                  # 空きのプログラム・フラッシュ (0x2da300-0x2dffff は純正の像とどのモジュールでも 0xff)
ENTRY = ORG                     # bitmapfx のつなぎが番地 30 xx xx でここへ跳ぶ
LIMIT = 0x2df000
VERSION = 1
MAGIC = 0x464c5348              # 'FLSH'
VARS, REPLY, ITEMS, RSTACK = 0x1063e00, 0x1063e40, 0x1063f00, 0x1063c00
METER_CMD = 0x2d7400            # tools/custom/sc8850_meterout.py の CMD (命令 14 METER、15 COUNTS)
DUMP_CMD = 0x2d2600             # tools/custom/sc8850_romdump.py DUMP (command 16、ROM 吸い出し版だけ)
MAPCAP_CMD = 0x2dbd00           # tools/custom/sc8850_mapcap.py mapcmd (command 17、ALL の INST MAP を外から、第 117 回)
STAGE, STAGE_END = 0x1064000, 0x1078000
RAMCODE, RAMCODE_END = 0x1079000, 0x107f000
BUF = 0x1020000
FLASH = 0x200000
DFLASH = 0xd00000               # データ ROM (LH28F160S5、64 KiB x 32、命令はプログラム側の LH28F800 と同じ)
PARSE, QPOST, SETFLAG, FLAGOBJ, FLAGBIT = 0x258b50, 0x25a846, 0x2942, 0xfffff154, 0x4000
PEDR, WP_BIT = 0xffff83b0, 0x0200
DWP_BIT = 0x0100                # データ ROM の WP# は PE8 (起動 ROM の対応チップ表 0x1110: LH28F160 は PEDR bit 8、LH28F800 は bit 9)
WDT_TCSR, WDT_RSTCSR, DMAOR = 0xffff8610, 0xffff8612, 0xffff86b0
GA_BASE = 0x6c0000               # ゲート・アレイ: +0x3a の bit 0 = サブ MCU のリセット (0 で押さえる)
HOLD_100MS = 201500              # dt / bf の繰り返しで約 100 ms (エミュの較正済みの計時で 235000 が 116.6 ms だった)

HANDLER_SRC = '''
entry:      sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov.l   r12,@-r15
            mov.l   r13,@-r15
            mov.l   r14,@-r15
            mov.l   #VARS,r8
            mov     r4,r10
            add     #8,r10              ; データ
            mov     r10,r11
scan:       mov.b   @r11+,r0
            cmp/pz  r0
            bt      scan
            add     #-2,r11             ; 終わり = チェックサムのバイト
            mov.b   @(6,r4),r0
            cmp/eq  #0,r0
            bt      c_begin
            cmp/eq  #1,r0
            bt      c_store
            cmp/eq  #2,r0
            bt      c_status_j
            cmp/eq  #3,r0
            bt      c_hash_j
            cmp/eq  #4,r0
            bt      c_commit_j
            cmp/eq  #5,r0
            bt      c_bench_j
            cmp/eq  #6,r0
            bt      c_diag_j
            cmp/eq  #7,r0
            bt      c_reset_j
            cmp/eq  #10,r0
            bt      c_peek_j
            cmp/eq  #11,r0
            bt      c_poke_j
            cmp/eq  #12,r0
            bt      c_lsp_j
            cmp/eq  #13,r0
            bt      c_lspw_j
            cmp/eq  #14,r0
            bt      c_mtr_j
            cmp/eq  #15,r0
            bt      c_mtr_j
            cmp/eq  #17,r0
            bt      c_map_j
            bra     out
            nop
c_mtr_j:    mov.l   #METER_CMD,r0
            jmp     @r0
            nop
c_map_j:    mov.l   #MAPCAP_CMD,r0
            jmp     @r0
            nop
c_diag_j:   mov.l   #DIAG_READ,r0
            jmp     @r0
            nop
c_reset_j:  mov.l   #DIAG_RESET,r0
            jmp     @r0
            nop
c_peek_j:   mov.l   #DIAG_PEEK,r0
            jmp     @r0
            nop
c_poke_j:   mov.l   #DIAG_POKE,r0
            jmp     @r0
            nop
c_lsp_j:    mov.l   #DIAG_LSP,r0
            jmp     @r0
            nop
c_lspw_j:   mov.l   #DIAG_LSPW,r0
            jmp     @r0
            nop
c_bench_j:  mov.l   #BENCH_ORG,r0
            jmp     @r0
            nop
c_status_j: bra     c_status
            nop
c_hash_j:   bra     c_hash
            nop
c_commit_j: bra     c_commit
            nop

; ---- BEGIN
c_begin:    mov     #0,r1               ; 書き込む先: データのバイトが 1 ならデータ ROM
            cmp/hs  r11,r10
            bt      bg_dev
            mov.b   @r10,r0
            cmp/eq  #1,r0
            movt    r1
bg_dev:     mov.l   r1,@(20,r8)
            mov.l   #MAGIC,r0
            mov.l   r0,@r8
            mov     #0,r0
            mov.l   r0,@(4,r8)
            mov.l   r0,@(12,r8)
            mov.l   r0,@(16,r8)
            mov.l   #STAGE,r0
            mov.l   r0,@(8,r8)
            bra     c_status
            nop

; ---- STORE: r9 ずれ、r12 レコード、r13 書きのポインター、r14 バイトの和、r7 限り
c_store:    mov.l   @r8,r0
            mov.l   #MAGIC,r1
            cmp/eq  r1,r0
            bf      out_j1
            mov.l   @(16,r8),r0
            tst     r0,r0
            bf      out_j1
            mov     r11,r0
            sub     r10,r0
            mov     #5,r1               ; ずれのセプテット 3 個 + 頭のバイト + データのバイト
            cmp/ge  r1,r0
            bt      st_ok
            bra     st_err
            mov     #1,r1
out_j1:     bra     out
            nop
st_ok:      mov.b   @r10+,r9
            shll8   r9
            shlr    r9
            mov.b   @r10+,r0
            or      r0,r9
            shll8   r9
            shlr    r9
            mov.b   @r10+,r0
            or      r0,r9
            mov.l   @(8,r8),r12
            mov     r12,r13
            add     #8,r13
            mov     #0,r14
            mov.l   #STAGE_END,r7
dgrp:       cmp/hs  r11,r10
            bt      ddone
            mov.b   @r10+,r5            ; 次の 7 個のビット 7
            mov     #7,r6
dbyte:      cmp/hs  r11,r10
            bt      ddone
            mov.b   @r10+,r0
            extu.b  r0,r0
            shlr    r5
            bf      dnb
            or      #0x80,r0
dnb:        cmp/hs  r7,r13
            bt      st_full
            mov.b   r0,@r13
            add     #1,r13
            add     r0,r14
            dt      r6
            bf      dbyte
            bra     dgrp
            nop
st_full:    bra     st_err
            mov     #3,r1
ddone:      mov     r13,r3
            sub     r12,r3
            add     #-8,r3              ; r3 = 数
            mov     #2,r1
            cmp/pl  r3
            bf      st_err
            mov     r3,r0
            or      r9,r0
            tst     #1,r0
            bf      st_err
            extu.w  r9,r0               ; 1 つのブロックの内
            add     r3,r0
            mov.l   #0x10000,r2
            cmp/hi  r2,r0
            bt      st_err
            mov.l   #0x100000,r2
            mov.l   @(20,r8),r0         ; データ ROM は 2 MiB
            tst     r0,r0
            bt      st_lim
            add     r2,r2
st_lim:     cmp/hs  r2,r9
            bt      st_err
            mov.l   r9,@r12
            mov.l   r3,@(4,r12)
            add     #3,r13
            mov     #-4,r0
            and     r0,r13
            mov.l   r13,@(8,r8)
            mov.l   @(4,r8),r0
            add     #1,r0
            mov.l   r0,@(4,r8)
            mov.l   @(12,r8),r0
            add     r14,r0
            add     r9,r0
            mov.l   r0,@(12,r8)
            bra     out
            nop
st_err:     mov.l   @(16,r8),r0         ; r1 = エラー、最初のものが残る
            tst     r0,r0
            bf      st_e1
            mov.l   r1,@(16,r8)
st_e1:      bra     out
            nop

; ---- STATUS
c_status:   mov     #2,r5
            bsr     rbeg
            nop
            mov     #VERSION,r0
            mov.b   r0,@r13
            add     #1,r13
            mov.l   @(16,r8),r0
            and     #0x7f,r0
            mov.b   r0,@r13
            add     #1,r13
            mov.l   @(4,r8),r0
            bsr     put7
            mov     #3,r1
            mov.l   @(12,r8),r0
            bsr     put7
            mov     #5,r1
            mov.l   @(8,r8),r0
            mov.l   #STAGE,r1
            sub     r1,r0
            bsr     put7
            mov     #3,r1
            bra     send
            nop

; ---- HASH
c_hash:     mov     #3,r5
            bsr     rbeg
            nop
            mov.b   @r10,r0
            and     #63,r0
            mov.b   r0,@r13
            add     #1,r13
            tst     #32,r0              ; 32-63: データ ROM のブロック 0-31
            bt      h_prog
            and     #31,r0
            shll16  r0
            mov.l   #DFLASH,r12
            bra     h_base
            add     r0,r12
h_prog:     and     #15,r0
            shll16  r0
            mov.l   #FLASH,r12
            add     r0,r12
h_base:
            mov     #16,r14
hpage:      mov     #0,r9               ; s1
            mov     #0,r10              ; s2
            mov.w   #2048,r11
hword:      mov.w   @r12+,r0
            extu.w  r0,r0
            add     r0,r9
            add     r9,r10
            dt      r11
            bf      hword
            shll16  r10
            extu.w  r9,r9
            or      r9,r10
            mov     r10,r0
            bsr     put7
            mov     #5,r1
            dt      r14
            bf      hpage
            bra     send
            nop

; ---- COMMIT
c_commit:   mov.l   @r8,r0
            mov.l   #MAGIC,r1
            cmp/eq  r1,r0
            bf      cm_bad
            mov.l   @(16,r8),r0
            tst     r0,r0
            bf      cm_bad
            mov     r11,r0
            sub     r10,r0
            cmp/eq  #8,r0
            bf      cm_bad
            bsr     get7
            mov     #3,r1
            mov.l   @(4,r8),r1
            cmp/pl  r1
            bf      cm_bad
            cmp/eq  r1,r0
            bf      cm_bad
            bsr     get7
            mov     #5,r1
            mov.l   @(12,r8),r1
            cmp/eq  r1,r0
            bt      cm_go
cm_bad:     mov.l   @(16,r8),r0
            tst     r0,r0
            bf      cm_st
            mov     #0x10,r0
            mov.l   r0,@(16,r8)
cm_st:      bra     c_status
            nop
cm_go:      stc     sr,r0
            or      #0xf0,r0
            ldc     r0,sr               ; 割り込みは止めたまま: 書き込み係はリセットで終わる
            mov.l   #DMAOR,r1
            mov     #0,r0
            mov.w   r0,@r1              ; DMAC を切る (液晶の転送)
            mov.l   #RAMIMG,r1
            mov.l   #RAMCODE,r2
            mov.l   #RAMLONGS,r3
cm_cp:      mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      cm_cp
            mov.l   #RAMCODE,r0
            jmp     @r0
            nop
            .pool

; ---- r5 = 命令: 返事の頭を REPLY に、r13 = ペイロードを置く所
rbeg:       mov.l   #REPLY,r13
            mov     #-16,r0
            mov.b   r0,@r13
            mov     #0x41,r0
            mov.b   r0,@(1,r13)
            mov     #0x10,r0
            mov.b   r0,@(2,r13)
            mov     #0x45,r0
            mov.b   r0,@(3,r13)
            mov     #0x12,r0
            mov.b   r0,@(4,r13)
            mov     #0x30,r0
            mov.b   r0,@(5,r13)
            mov     #0x7f,r0
            mov.b   r0,@(6,r13)
            mov     r5,r0
            mov.b   r0,@(7,r13)
            rts
            add     #8,r13

; ---- r0 = 値、r1 = セプテットの数: r13 に書き (上位から)、r13 を進める。r0-r3 を使う
put7:       add     r1,r13
            mov     r13,r3
p7l:        mov     r0,r2
            and     #0x7f,r0
            add     #-1,r3
            mov.b   r0,@r3
            mov     r2,r0
            shlr2   r0
            shlr2   r0
            shlr2   r0
            shlr    r0
            dt      r1
            bf      p7l
            rts
            nop

; ---- r1 = r10 から読むセプテットの数 (進める) -> r0。r1、r2 を使う
get7:       mov     #0,r0
g7l:        shll8   r0
            shlr    r0
            mov.b   @r10+,r2
            or      r2,r0
            dt      r1
            bf      g7l
            rts
            nop

; ---- r13 = ペイロードの終わり: チェックサム、F7、構文解析、出力のキューへ投函
send:       mov.l   #REPLY,r1
            mov     r1,r2
            add     #5,r2
            mov     #0,r3
sn_sum:     cmp/hs  r13,r2
            bt      sn_end
            mov.b   @r2+,r0
            bra     sn_sum
            add     r0,r3
sn_end:     neg     r3,r0
            and     #0x7f,r0
            mov.b   r0,@r13
            mov     #-9,r0
            mov.b   r0,@(1,r13)
            add     #2,r13
            sub     r1,r13
            mov     r1,r4
            mov     r13,r5
            mov.l   #ITEMS,r6
            mov.l   #PARSE,r0
            jsr     @r0
            mov     #0,r7
            exts.w  r0,r8
            mov.l   #ITEMS,r9
sn_post:    cmp/pl  r8
            bf      sn_flag
            mov.l   @r9+,r4
            mov     #2,r5
            mov.l   #QPOST,r0
            jsr     @r0
            nop
            bra     sn_post
            add     #-1,r8
sn_flag:    mov.l   #FLAGOBJ,r4
            mov.w   #FLAGBIT,r5
            mov.l   #SETFLAG,r0
            jsr     @r0
            nop
out:        mov.l   @r15+,r14
            mov.l   @r15+,r13
            mov.l   @r15+,r12
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            mov     #18,r0              ; 純正の係なし
            .pool
'''

# BENCH (30 05 00 id N(3)): テスト `id` & 63 (BENCH_TESTS) を N 回、割り込みを止めて (旗 4 でなければ)、(id のビット 6 でなければ)
# DMAC を止めて時間を測る。CPU のステートは、MTU ch2 を phi/1 で ch1 へ縦続したもので数える (どちらもファームは使わない)。返事
# 30 7F 05 id states(5) N(3)。ループは位置に依らない: DRAM のものは同じバイトの写しを動かす。係から
# レジスターを保存した状態で入る (r10 = データ、r11 = データの終わり)。係の `send` から出る。
BENCH_ORG, BENCH_TAB, BENCH_LOOPS, BRAM = 0x2dd000, 0x2dd400, 0x2dd800, 0x107e000
IRAM_T, IRAM_SAVE = 0xfffffb80, 0x107e100        # 旗 2 のテストのために借りるチップの中の RAM (保存して戻す)
TSTR, TCR1, TCR2, TCNT1, TCNT2 = 0xffff8240, 0xffff8280, 0xffff82a0, 0xffff8286, 0xffff82a6
BENCH_SRC = '''
bench:      mov     r11,r0
            sub     r10,r0
            cmp/eq  #4,r0
            bt      b_ok
            mov.l   #H_OUT,r0
            jmp     @r0
            nop
b_ok:       mov.b   @r10+,r9            ; id
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #3,r1
            mov     r0,r11              ; N
            mov     r9,r0
            and     #63,r0
            mov     #BENCH_COUNT,r1     ; 表を超えた id (新しいホストの道具) は何もしない
            cmp/hs  r1,r0
            bf      b_known
            mov.l   #H_OUT,r0
            jmp     @r0
            nop
b_known:    mov     r0,r1
            shll2   r1
            mov     r1,r2
            shll    r2
            add     r2,r1               ; id x 12
            mov.l   #BENCH_TAB,r0
            add     r0,r1
            mov.l   @r1,r12             ; ループ
            mov.l   @(4,r1),r14         ; その r1
            mov.l   @(8,r1),r0          ; 1: DRAM から動かす、2: チップの中の RAM から、4: 割り込みを止めない
            mov     r0,r13              ; (ループは r13 を保つ。copy64 は r2 / r5 を使う)
            stc     sr,r8
            tst     #4,r0
            bf      b_irq
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr               ; ここから止める: チップの中の RAM を借りられる
b_irq:      mov     r13,r0
            tst     #3,r0
            bt      b_flash
            tst     #2,r0
            bt      b_dram
            mov.l   #IRAM_T,r1          ; 使うチップの中の RAM を保存する
            mov.l   #IRAM_SAVE,r2
            mov     #16,r3
b_sv:       mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      b_sv
            mov.l   #IRAM_T,r2
            bra     b_copy
            nop
b_dram:     mov.l   #BRAM,r2
b_copy:     mov     r12,r1
            mov     r2,r12
            mov     #16,r3              ; 64 バイト
b_cp:       mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      b_cp
b_flash:
            mov.l   #DMAOR,r1
            mov.w   @r1,r0
            mov     r0,r7
            mov     r9,r0
            tst     #0x40,r0
            bf      b_dma
            mov     #0,r0
            mov.w   r0,@r1
b_dma:      mov.l   #TSTR,r6
            mov.b   @r6,r0
            and     #0xf9,r0
            mov.b   r0,@r6
            mov.l   #TCR1,r1
            mov     #7,r0               ; ch1 は ch2 のあふれを数える
            mov.b   r0,@r1
            mov.l   #TCR2,r1
            mov     #0,r0               ; ch2 は phi/1、止めずに回す
            mov.b   r0,@r1
            mov.l   #TCNT1,r1
            mov.w   r0,@r1
            mov.l   #TCNT2,r1
            mov.w   r0,@r1
            mov     r14,r1
            mov     r11,r3
            mov     r13,r4
            shlr8   r4                  ; テストの引数 (旗 >> 8)
            mov.b   @r6,r0
            or      #6,r0
            mov.b   r0,@r6              ; 始め
            jsr     @r12
            nop
            mov.b   @r6,r0
            and     #0xf9,r0
            mov.b   r0,@r6              ; 止め
            mov.l   #TCNT1,r1
            mov.w   @r1,r14
            shll16  r14
            mov.l   #TCNT2,r1
            mov.w   @r1,r0
            extu.w  r0,r0
            or      r0,r14              ; ステート
            mov.l   #DMAOR,r1
            mov.w   r7,@r1
            mov     r13,r0
            tst     #2,r0
            bt      b_nores
            mov.l   #IRAM_SAVE,r1       ; チップの中の RAM を返す
            mov.l   #IRAM_T,r2
            mov     #16,r3
b_rs:       mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      b_rs
b_nores:    ldc     r8,sr
            mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #5,r5
            mov     r9,r0
            mov.b   r0,@r13
            add     #1,r13
            mov     r14,r0
            mov.l   #H_PUT7,r2
            jsr     @r2
            mov     #5,r1
            mov     r11,r0
            mov.l   #H_PUT7,r2
            jsr     @r2
            mov     #3,r1
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
'''

# 時間を測るループ (r1 = 番地、r3 = N。どれも 64 バイト以下、位置に依らない、r0 r1 r3 だけを使う)。
BENCH_LOOPS_SRC = {
    'empty': 'l: dt r3\n bf l\n rts\n nop',
    'nop8': 'l: ' + ' nop\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'ldl8': 'l: ' + ' mov.l @r1,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'ldw8': 'l: ' + ' mov.w @r1,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'ldb8': 'l: ' + ' mov.b @r1,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'stl8': 'l: ' + ' mov.l r0,@r1\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'seql8': 'l: ' + ' mov.l @r1+,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'stb8': 'l: ' + ' mov.b r0,@r1\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'stw8': 'l: ' + ' mov.w r0,@r1\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    'mull8': 'l: ' + ' mul.l r0,r0\n' * 8 + ' dt r3\n bf l\n rts\n nop',
    # 内蔵 ROM の long の写し 0x780 (r0 = バイト数 <= 64、r1 = 先、r2 = 元): r1 + 64 から r1 へ 64 バイト
    'copy64': ' sts.l pr,@-r15\n mov #120,r5\n shll2 r5\n shll2 r5\n mov r1,r2\n add #64,r2\n'
              'l: jsr @r5\n mov #64,r0\n dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop',
    'bra': 'l: dt r3\n bt e\n bra l\n nop\ne: rts\n nop',
    'bsr': ' sts.l pr,@-r15\nl: bsr f\n nop\n dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop\nf: rts\n nop',
    'bfs': 'l: dt r3\n bf/s l\n nop\n rts\n nop',
    # DRAM の 2 つの行を交互に: r2 = r1 + 64 KiB (別の行) / r1 + 64 バイト (同じ行)
    'altfar': ' mov #1,r2\n shll16 r2\n add r1,r2\nl: ' + ' mov.l @r1,r0\n mov.l @r2,r0\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    'altnear': ' mov r1,r2\n add #64,r2\nl: ' + ' mov.l @r1,r0\n mov.l @r2,r0\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    'altd': ' mov r1,r2\n add r4,r2\nl: ' + ' mov.l @r1,r0\n mov.l @r2,r0\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    # USB の受信の郵便受け (r1 = 0x580000): バイトを待ち (状態のビット 0)、読む。N バイト、または約 400 万回見て諦める
    'rxpoll': ' mov #64,r2\n shll16 r2\nl: mov.b @(1,r1),r0\n tst #1,r0\n bf g\n dt r2\n bf l\n rts\n nop\n'
              'g: mov.b @r1,r0\n dt r3\n bf l\n rts\n nop',
    # USB の送信の郵便受け (r1 = 0x540000): N 個のパケット 0F FE 00 00 (ケーブル 0、アクティブ・センシング)。最初のバイトは
    # ファームの PutUsbMidi と同じく A0 = 1 の別名を通す。各バイトは状態のビット 1 (サブ MCU が前のものを取っていない) が消えてから
    'txpoll': ' sts.l pr,@-r15\n mov #64,r2\n shll16 r2\n'
              'l: bsr w\n nop\n mov #15,r0\n mov.b r0,@(1,r1)\n bsr w\n nop\n mov #-2,r0\n mov.b r0,@r1\n'
              ' bsr w\n nop\n mov #0,r0\n mov.b r0,@r1\n bsr w\n nop\n mov #0,r0\n mov.b r0,@r1\n'
              ' dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop\n'
              'w: mov.b @(1,r1),r0\n tst #2,r0\n bt d\n dt r2\n bf w\nd: rts\n nop',
    # 受信の郵便受けのバイトの間 (r1 = 0x580000、N バイト): バイトごとに前のものからの MTU ch2 の数を、
    # DIAG + 12 (USB-MIDI のパケットを始めるバイト、状態のビット 2) か DIAG + 20 (ほか) に足し、数は + 16 / + 24 に
    'rxgap': ' mov.l r6,@-r15\n mov.l r7,@-r15\n mov.l #0xffff82a6,r4\n mov.l #0x100f00c,r2\n mov #0,r0\n'
             ' mov.l r0,@r2\n mov.l r0,@(4,r2)\n mov.l r0,@(8,r2)\n mov.l r0,@(12,r2)\n mov #64,r6\n shll16 r6\n'
             ' mov.w @r4,r5\n extu.w r5,r5\n'
             'l: mov.b @(1,r1),r0\n tst #1,r0\n bf g\n dt r6\n bf l\n bra x\n nop\n'
             'g: tst #4,r0\n mov.b @r1,r0\n movt r7\n shll2 r7\n shll r7\n add r2,r7\n'
             ' mov.w @r4,r0\n sub r5,r0\n extu.w r0,r0\n add r0,r5\n'
             ' mov.l @r7,r6\n add r0,r6\n mov.l r6,@r7\n mov.l @(4,r7),r6\n add #1,r6\n mov.l r6,@(4,r7)\n'
             ' mov #64,r6\n shll16 r6\n dt r3\n bf l\n'
             'x: mov.l @r15+,r7\n mov.l @r15+,r6\n rts\n nop\n .pool',
    'xpmix': 'l: ' + ' mov.l r0,@r1\n nop\n nop\n nop\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    'altfarw': ' mov #1,r2\n shll16 r2\n add r1,r2\nl: ' + ' mov.l @r1,r0\n mov.l r0,@r2\n' * 4 + ' dt r3\n bf l\n rts\n nop',
    # 2026-10-21: 内蔵 ROM の上のコードの重さ (実機はエミュより約 2 % 遅い、BENCH 16)。r1 = 内蔵 ROM の副作用のない関数、1 周に 4 回呼ぶ
    'rcall': ' sts.l pr,@-r15\nl: ' + ' jsr @r1\n nop\n' * 4 + ' dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop',
    # 内蔵 ROM のコピー 0x780 を r4 バイト (4 の倍数、<= 64): r1 + 64 から r1 へ
    'copyn': ' sts.l pr,@-r15\n mov #120,r5\n shll2 r5\n shll2 r5\n mov r1,r2\n add #64,r2\n'
             'l: jsr @r5\n mov r4,r0\n dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop',
    # 2026-12-18 (Build 0160): DMAC ch0 の自動要求・バースト・ロング単位で r4 ロングを r1 + 0x400 から r1 へ写し、TE を待つ (約 100 万回で諦める)。
    # ch1 (液晶) は DE を一時 0 にして止め、DMAOR の DME を立てて転送し、最後に DME を 0 (ベンチの状態) に戻して ch1 の CHCR を書き戻す
    'dmacp': ' mov.l r6,@-r15\n mov.l r7,@-r15\n mov.l r8,@-r15\n mov.l #0xffff86c0,r5\n mov.l #0xffff86dc,r6\n mov.l @r6,r7\n'
             ' mov #-2,r0\n and r7,r0\n mov.l r0,@r6\n mov.l #0xffff86b0,r2\n mov #1,r0\n mov.w r0,@r2\n'
             'l: mov #4,r0\n shll8 r0\n add r1,r0\n mov.l r0,@r5\n mov.l r1,@(4,r5)\n mov.l r4,@(8,r5)\n'
             ' mov #16,r8\n shll16 r8\n mov.l #0x5431,r0\n mov.l r0,@(12,r5)\n'
             'w: mov.l @(12,r5),r0\n tst #2,r0\n bf d\n dt r8\n bf w\n'
             'd: mov #0,r0\n mov.l r0,@(12,r5)\n dt r3\n bf l\n'
             ' mov #0,r0\n mov.w r0,@r2\n mov.l r7,@r6\n mov.l @r15+,r8\n mov.l @r15+,r7\n rts\n mov.l @r15+,r6\n .pool',
    # 2026-12-18 (Build 0161): r4 ロング (4 の倍数) を r1 + 0x400 から r1 へ、4 つ読んでから 4 つ書く (DRAM の行の切り替えを 4 ロングに 1 回へ)
    'cp4': ' mov.l r6,@-r15\n mov.l r7,@-r15\n mov.l r8,@-r15\n mov.l r3,@-r15\n'
           'l: mov #4,r0\n shll8 r0\n add r1,r0\n mov r1,r2\n mov r4,r8\n shlr2 r8\n'
           'c: mov.l @r0+,r5\n mov.l @r0+,r6\n mov.l @r0+,r7\n mov.l @r0+,r3\n'
           ' mov.l r5,@r2\n mov.l r6,@(4,r2)\n mov.l r7,@(8,r2)\n mov.l r3,@(12,r2)\n dt r8\n bf/s c\n add #16,r2\n'
           ' mov.l @r15,r3\n dt r3\n mov.l r3,@r15\n bf l\n'
           ' add #4,r15\n mov.l @r15+,r8\n mov.l @r15+,r7\n rts\n mov.l @r15+,r6',
    # 同じく 8 つ読んでから 8 つ書く
    'cp8': ' mov.l r6,@-r15\n mov.l r7,@-r15\n mov.l r8,@-r15\n mov.l r9,@-r15\n mov.l r10,@-r15\n mov.l r11,@-r15\n mov.l r12,@-r15\n mov.l r13,@-r15\n mov.l r3,@-r15\n'
           'l: mov #4,r0\n shll8 r0\n add r1,r0\n mov r1,r2\n mov r4,r13\n shlr r13\n shlr2 r13\n'
           'c: mov.l @r0+,r5\n mov.l @r0+,r6\n mov.l @r0+,r7\n mov.l @r0+,r8\n mov.l @r0+,r9\n mov.l @r0+,r10\n mov.l @r0+,r11\n mov.l @r0+,r12\n'
           ' mov.l r5,@r2\n mov.l r6,@(4,r2)\n mov.l r7,@(8,r2)\n mov.l r8,@(12,r2)\n mov.l r9,@(16,r2)\n mov.l r10,@(20,r2)\n mov.l r11,@(24,r2)\n mov.l r12,@(28,r2)\n'
           ' dt r13\n bf/s c\n add #32,r2\n'
           ' mov.l @r15,r3\n dt r3\n mov.l r3,@r15\n bf l\n'
           ' add #4,r15\n mov.l @r15+,r13\n mov.l @r15+,r12\n mov.l @r15+,r11\n mov.l @r15+,r10\n mov.l @r15+,r9\n mov.l @r15+,r8\n mov.l @r15+,r7\n rts\n mov.l @r15+,r6',
    # 同じ 64 バイトを、フラッシュ 0x200000 から r1 へ
    'copyf': ' sts.l pr,@-r15\n mov #120,r5\n shll2 r5\n shll2 r5\n'
             'l: mov #32,r2\n shll16 r2\n jsr @r5\n mov #64,r0\n dt r3\n bf l\n lds.l @r15+,pr\n rts\n nop',
}
DRAM_T = 0x1064000             # 置き場 (フラッシュの更新の外では空き)
# id: (ループ, 番地, 旗: 1 DRAM から / 2 チップの中の RAM から / 4 割り込みを止めない、ビット 8- = ループへの r4; 説明)
BENCH_TESTS = [
    ('empty', 0, 0, 'ループの手間、コードはフラッシュ'),
    ('empty', 0, 1, 'ループの手間、コードは DRAM'),
    ('nop8', 0, 0, 'nop 8 個、コードはフラッシュ'),
    ('nop8', 0, 1, 'nop 8 個、コードは DRAM'),
    ('ldl8', DRAM_T, 0, 'DRAM の long の読み 8 回 (1 つの番地)、コードはフラッシュ'),
    ('ldl8', DRAM_T, 1, 'DRAM の long の読み 8 回、コードは DRAM'),
    ('ldl8', 0x200000, 0, 'フラッシュの long の読み 8 回、コードはフラッシュ'),
    ('ldl8', 0xfffff000, 0, 'チップの中の RAM の long の読み 8 回、コードはフラッシュ'),
    ('ldb8', TSTR, 0, 'チップの中の周辺のバイトの読み 8 回 (MTU TSTR)'),
    ('stl8', DRAM_T, 0, 'DRAM の long の書き 8 回 (1 つの番地)'),
    ('seql8', DRAM_T, 0, 'DRAM の long の読み 8 回、連続 (N x 32 バイト、N <= 2560)'),
    ('ldw8', DRAM_T, 0, 'DRAM の語の読み 8 回'),
    ('ldb8', 0x5c0003, 0, 'LSP の状態のバイトの読み 8 回 (0x5c0003)'),
    ('ldw8', 0xa83910, 0, 'XP の語の読み 8 回 (0xa83910)'),
    ('nop8', 0, 2, 'nop 8 個、コードはチップの中の RAM'),
    ('ldl8', DRAM_T, 2, 'DRAM の long の読み 8 回、コードはチップの中の RAM'),
    ('copy64', DRAM_T, 0, '内蔵 ROM の写し 0x780、DRAM から DRAM へ 64 バイト'),
    ('bra', 0, 0, 'dt、bt (跳ばない)、bra + nop のスロット'),
    ('bsr', 0, 0, 'bsr + nop、rts + nop、dt、bf'),
    ('bfs', 0, 0, 'dt、bf/s + nop のスロット'),
    ('mull8', 0, 0, 'mul.l 8 個'),
    ('ldw8', 0x200000, 0, 'フラッシュの語の読み 8 回'),
    ('stb8', DRAM_T, 0, 'DRAM のバイトの書き 8 回'),
    ('nop8', 0, 2, '(繰り返し) nop 8 個、コードはチップの中の RAM'),
    # XP チップ 2 (0xa80000)、ボイス 63 のピッチの書き先 (0x1200 + 4 x voice): ベンチの間は鳴らず、そのボイスの次の
    # ノート・オンでファームが書き直す
    ('stl8', 0xa812fc, 0, 'XP の long の書き 8 回 (ボイスのレジスター)'),
    ('stw8', 0xa812fe, 0, 'XP の語の書き 8 回 (ボイスのレジスター)'),
    ('ldl8', 0xa83910, 0, 'XP の long の読み 8 回 (0xa83910)'),
    ('empty', 0, 4, '割り込みを止めない空のループ (割り込みとほかのタスクが取る時間)'),
    ('altfar', DRAM_T, 2, 'DRAM の long の読み 8 回、2 つの行を交互に、コードはチップの中の RAM'),
    ('altnear', DRAM_T, 2, 'DRAM の long の読み 8 回、1 つの行の 2 つの番地を交互に、コードはチップの中の RAM'),
    ('altfarw', DRAM_T, 2, '4 x (DRAM の行 A を読み、行 B に書く)、コードはチップの中の RAM'),
    ('altfar', DRAM_T, 0, 'DRAM の long の読み 8 回、2 つの行を交互に、コードはフラッシュ'),
    ('ldl8', DRAM_T, 2, '(15 の繰り返し) DRAM の long の読み 8 回、1 つの番地、コードはチップの中の RAM'),
    ('altd', DRAM_T, 2 | 0x10000, 'DRAM の long の読み 8 回、0x100 離れた 2 つの番地を交互に、コードはチップの中の RAM'),
    ('altd', DRAM_T, 2 | 0x20000, 'DRAM の long の読み 8 回、0x200 離れた 2 つの番地を交互に、コードはチップの中の RAM'),
    ('altd', DRAM_T, 2 | 0x40000, 'DRAM の long の読み 8 回、0x400 離れた 2 つの番地を交互に、コードはチップの中の RAM'),
    ('altd', DRAM_T, 2 | 0x80000, 'DRAM の long の読み 8 回、0x800 離れた 2 つの番地を交互に、コードはチップの中の RAM'),
    ('altd', DRAM_T, 2 | 0x100000, 'DRAM の long の読み 8 回、0x1000 離れた 2 つの番地を交互に、コードはチップの中の RAM'),
    ('ldl8', 0x107e400, 1, 'DRAM の long の読み 8 回、コードはデータの 1 KiB 上の DRAM'),
    ('ldl8', 0x107e040, 1, 'DRAM の long の読み 8 回、コードはデータの 64 バイト上の DRAM'),
    ('stl8', 0xa812fc, 2, 'XP の long の書き 8 回 (ボイスのレジスター)、コードはチップの中の RAM'),
    ('stw8', 0xa812fe, 2, 'XP の語の書き 8 回 (ボイスのレジスター)、コードはチップの中の RAM'),
    ('ldl8', 0xa83910, 2, 'XP の long の読み 8 回、コードはチップの中の RAM'),
    ('ldw8', 0xa83910, 2, 'XP の語の読み 8 回、コードはチップの中の RAM'),
    ('xpmix', 0xa812fc, 2, '4 x (XP の long の書き、nop 3 個)、コードはチップの中の RAM'),
    ('rxpoll', 0x580000, 0, 'USB の受信の郵便受け: サブ MCU から 1 バイト (ホストが SysEx を浴びせる。N = バイト数)'),
    ('txpoll', 0x540000, 0, 'USB の送信の郵便受け: サブ MCU へ 4 バイトのパケット 1 個 (ホストへアクティブ・センシング。N = パケット数)'),
    ('rxgap', 0x580000, 0, 'USB の受信の郵便受けのバイトの間を種類ごとに DIAG へ (ホストが浴びせる。30 06 00 で読む)'),
    # 2026-10-21 (Build 0093): 内蔵 ROM の上のコード (発音の処理の 64 %) の重さ。副作用のない関数と、コピー 0x780 の長さ違い
    ('rcall', 0x9468, 0, '内蔵 ROM 0x9468 を 4 回呼ぶ (rts、nop)'),
    ('rcall', 0x946c, 0, '内蔵 ROM 0x946c を 4 回呼ぶ (ALU の演算 5 個: バイトの入れ替え)'),
    ('rcall', 0x9478, 0, '内蔵 ROM 0x9478 を 4 回呼ぶ (ROM からの PC 相対の読み)'),
    ('rcall', 0x948a, 0, '内蔵 ROM 0x948a を 4 回呼ぶ (DRAM のバイトの読み)'),
    ('copyn', DRAM_T, 0, '内蔵 ROM の写し 0x780、0 バイト (呼び出し、表の跳び、戻り)'),
    ('copyn', DRAM_T, 0x400, '内蔵 ROM の写し 0x780、DRAM から DRAM へ 4 バイト'),
    ('copyn', DRAM_T, 0x1000, '内蔵 ROM の写し 0x780、DRAM から DRAM へ 16 バイト'),
    ('copyn', DRAM_T, 0x4000, '内蔵 ROM の写し 0x780、DRAM から DRAM へ 64 バイト (16 と同じ形で)'),
    ('copyf', DRAM_T, 0, '内蔵 ROM の写し 0x780、フラッシュから DRAM へ 64 バイト'),
    ('rcall', 0x9468, 2, '内蔵 ROM 0x9468 を 4 回呼ぶ、ループはチップの中の RAM'),
    ('rcall', 0x946c, 2, '内蔵 ROM 0x946c を 4 回呼ぶ、ループはチップの中の RAM'),
    # 2026-12-18 (Build 0160): ボイスの状態の写しを DMA に任せられるか (DMA は DMAC を止めた状態から自分で DME を立てる)
    ('dmacp', DRAM_T, 0x3e00, 'DMAC ch0 のバーストの写し、DRAM から DRAM へ 62 long (0x400 離れ)、TE を待つ、コードはフラッシュ'),
    # 2026-12-18 (Build 0161): まとめて読み書きする写し (Build 0160 の dmacp 16 ロングと cpucp 2 つは外した: 結果は local/analysis/serv_room/README.md)
    ('cp4', DRAM_T, 0x1000, 'DRAM から DRAM へ 16 long の写し (0x400 離れ)、4 回読んで 4 回書く、コードはフラッシュ'),
    ('cp4', DRAM_T, 0x4000, 'DRAM から DRAM へ 64 long の写し (0x400 離れ)、4 回読んで 4 回書く、コードはフラッシュ'),
    ('cp8', DRAM_T, 0x4000, 'DRAM から DRAM へ 64 long の写し (0x400 離れ)、8 回読んで 8 回書く、コードはフラッシュ'),
    ('cp4', DRAM_T, 0x4002, 'DRAM から DRAM へ 64 long の写し (0x400 離れ)、4 回読んで 4 回書く、コードはチップの中の RAM'),
]


def bench_loops():
    out, addrs = b'', {}
    for name, src in BENCH_LOOPS_SRC.items():
        org = BENCH_LOOPS + len(out)
        code, _ = SA.assemble(org, src)
        assert len(code) <= 128, name          # (DRAM / チップの中の RAM から動かしてよいのは 64 バイト以下のループだけ)
        addrs[name] = org
        out += code + b'\x00\x09' * ((-len(code)) % 64 // 2)
    return out, addrs


def bench_code(hl):
    names = dict(H_OUT=hl['out'], H_GET7=hl['get7'], H_RBEG=hl['rbeg'], H_PUT7=hl['put7'], H_SEND=hl['send'],
                 BENCH_COUNT=len(BENCH_TESTS))
    code, _ = SA.assemble(BENCH_ORG, _src(BENCH_SRC, names))
    assert BENCH_ORG + len(code) <= BENCH_TAB
    loops, addrs = bench_loops()
    tab = b''.join(struct.pack('>III', addrs[l], a, d) for l, a, d, _ in BENCH_TESTS)
    assert len(BENCH_TESTS) <= 64 and BENCH_TAB + len(tab) <= BENCH_LOOPS
    loop_size = {n: len(SA.assemble(0, s)[0]) for n, s in BENCH_LOOPS_SRC.items()}
    assert all(loop_size[l] <= 64 for l, a, f, _ in BENCH_TESTS if f & 3), 'a DRAM / on-chip RAM loop over 64 bytes'
    assert BENCH_LOOPS + len(loops) <= DIAG_ORG
    return [(BENCH_ORG, code), (BENCH_TAB, tab), (BENCH_LOOPS, loops)]


# DIAG: 起動時の USB サブ MCU へのプログラムの転送 (0x27607a、0x2761c6 でリテラル 0x2761f4 を通して呼ばれる) を、
# MTU ch1/ch2 で測って DRAM の DIAG へ (起動時に消されない: 0x1004d34-0x1013740 はファームが触らない): +0 ステート、
# +4 'BOOT'、+8 起動の数。30 06 00 は 30 7F 06 + DIAG の 8 個の long (各 5 セプテット) を返す。
DIAG_ORG, DIAG, DIAG_MAGIC = 0x2de000, 0x100f000, 0x424f4f54
LSP_HOST, LSP_DUMP = 0x5c0000, 0x1064000      # 30 0C: LSP をホストの口から置き場へ読む
BOOT_POOL, BOOT_FN = 0x2761f4, 0x27607a
BOOT_CALL = 0x2de800    # 2026-10-21: tools/custom/sc8850_bootretry.py の WAIT (時間切れとサブ MCU の立ち上げ直しのあと BOOT_FN へ)
DIAG_SRC = '''
boot:       sts.l   pr,@-r15
            mov.l   #TSTR,r1
            mov.b   @r1,r0
            and     #0xf9,r0
            mov.b   r0,@r1
            mov.l   #TCR1,r1
            mov     #7,r0
            mov.b   r0,@r1
            mov.l   #TCR2,r1
            mov     #0,r0
            mov.b   r0,@r1
            mov.l   #TCNT1,r1
            mov.w   r0,@r1
            mov.l   #TCNT2,r1
            mov.w   r0,@r1
            mov.l   #TSTR,r1
            mov.b   @r1,r0
            or      #6,r0
            mov.b   r0,@r1
            mov.l   #BOOT_CALL,r0
            jsr     @r0
            nop
            mov     r0,r7
            mov.l   #TSTR,r1
            mov.b   @r1,r0
            and     #0xf9,r0
            mov.b   r0,@r1
            mov.l   #TCNT1,r1
            mov.w   @r1,r2
            shll16  r2
            mov.l   #TCNT2,r1
            mov.w   @r1,r0
            extu.w  r0,r0
            or      r0,r2
            mov.l   #DIAG,r1
            mov.l   r2,@r1
            mov.l   #DIAG_MAGIC,r0
            mov.l   @(4,r1),r2
            cmp/eq  r0,r2
            bt      b_cnt
            mov     #0,r2
            mov.l   r2,@(8,r1)
            mov.l   r0,@(4,r1)
b_cnt:      mov.l   @(8,r1),r2
            add     #1,r2
            mov.l   r2,@(8,r1)
            mov     r7,r0
            lds.l   @r15+,pr
            rts
            nop
            .pool
dread:      mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #6,r5
            mov.l   #DIAG,r9
            mov     #8,r10
dr_l:       mov.l   @r9+,r0
            mov.l   #H_PUT7,r2
            jsr     @r2
            mov     #5,r1
            dt      r10
            bf      dr_l
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
            .pool

; ---- 30 0A 00 (size, address(5))...: 割り込みを止めて読む、返事 30 7F 0A value(5)... (size 1 / 2 / 4、0 で広げる)
peek:       mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #10,r5
            stc     sr,r8
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr
pk_l:       cmp/hs  r11,r10
            bt      pk_end
            mov.b   @r10+,r9
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #5,r1
            mov     r0,r12
            mov     r9,r0
            cmp/eq  #1,r0
            bf      pk_2
            mov.b   @r12,r0
            bra     pk_put
            extu.b  r0,r0
pk_2:       cmp/eq  #2,r0
            bf      pk_4
            mov.w   @r12,r0
            bra     pk_put
            extu.w  r0,r0
pk_4:       mov.l   @r12,r0
pk_put:     mov.l   #H_PUT7,r2
            jsr     @r2
            mov     #5,r1
            bra     pk_l
            nop
pk_end:     ldc     r8,sr
            mov.l   #H_SEND,r0
            jmp     @r0
            nop

; ---- 30 0B 00 (size, address(5), value(5))...: 割り込みを止めて書く、返事 30 7F 0B (中身なし)
poke:       stc     sr,r8
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr
po_l:       cmp/hs  r11,r10
            bt      po_end
            mov.b   @r10+,r9
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #5,r1
            mov     r0,r12
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #5,r1
            mov     r0,r13
            mov     r9,r0
            cmp/eq  #1,r0
            bf      po_2
            mov     r13,r0
            bra     po_l
            mov.b   r0,@r12
po_2:       cmp/eq  #2,r0
            bf      po_4
            bra     po_l
            mov.w   r13,@r12
po_4:       bra     po_l
            mov.l   r13,@r12
po_end:     ldc     r8,sr
            mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #11,r5
            mov.l   #H_SEND,r0
            jmp     @r0
            nop

; ---- 30 0C 00: LSP のホストの空間 0x000-0x1ff (リング、プログラム) を、ホストの口から読む (読みの番地 0x5c0009 / 08、
;      データ 0x5c0002 / 01 / 00、エミュの模型と同じ)。割り込みを止め、DRAM の LSP_DUMP へ long で。返事 30 7F 0C。
;      peek で読み戻す。ペイロードのバイト = モード: 1 = ホストの番地 0 を 512 回読む (各回は準備のビットを待つ、約
;      1 標本: リングのずれが順に出る)、2 tag(5) = 番地 0 がその印を持つまで見張り、その後に下がる番地を 512 回読む
;      = 論理的なリングの 1 マス (印の次のもの) を毎標本 (第 89 回)。残りの見張りの数は [512] に。
lspdump:    stc     sr,r8
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr
            mov.l   #LSP_HOST,r1
            mov.l   #LSP_DUMP,r2
            mov     #0,r6               ; r6 = モード: 0 番地 0-0x1ff、1 番地 0 x 512 (リングのずれが順に)、
            cmp/hs  r11,r10             ; 2 tag(5): 番地 0 が印を持つまで見張り、その後に下がる番地を 512 回読む
            bt      ld_m                ; (0, 0x7f, 0x7e, ...) = 印の次の論理的なマスを毎標本
            mov.b   @r10+,r6
ld_m:       mov     r6,r0
            cmp/eq  #2,r0
            bf      ld_s
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #5,r1
            mov     r0,r13
            mov.l   #LSP_HOST,r1        ; (get7 は r0-r2 を使う)
            mov.l   #LSP_DUMP,r2
            mov.w   #8000,r12
ld_f:       bsr     ld_rd
            mov     #0,r0
            cmp/eq  r13,r4
            bt      ld_s
            dt      r12
            bf      ld_f
ld_s:       mov     #0,r3
            mov.w   #0x200,r5
ld_l:       bsr     ld_rd
            mov     r3,r0
            mov.l   r4,@r2
            add     #4,r2
            mov     r6,r0
            cmp/eq  #1,r0
            bt      ld_n
            cmp/eq  #2,r0
            bf      ld_inc
            add     #-1,r3
            mov     r3,r0
            and     #0x7f,r0
            bra     ld_n
            mov     r0,r3
ld_inc:     add     #1,r3
ld_n:       dt      r5
            bf      ld_l
            mov.l   r12,@r2             ; モード 2: 残りの見張りの数 (0 = 印が見つからない)
            ldc     r8,sr
            mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #12,r5
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
ld_rd:      mov     r0,r7               ; r4 = 番地 r0 の LSP のホストの語 (0x5c0003 のビット 0 を待つ、約 1 標本)
            shlr8   r0
            mov.b   r0,@(9,r1)
            mov     r7,r0
            mov.b   r0,@(8,r1)
            mov.w   #4000,r7
ld_w:       mov.b   @(3,r1),r0
            tst     #1,r0
            bt      ld_r
            dt      r7
            bf      ld_w
ld_r:       mov.b   @(2,r1),r0
            extu.b  r0,r4
            shll16  r4
            mov.b   @(1,r1),r0
            extu.b  r0,r0
            shll8   r0
            or      r0,r4
            mov.b   @(0,r1),r0
            extu.b  r0,r0
            or      r0,r4
            rts
            nop
            .pool

; ---- 30 0D 00 (address(2), word(4))...: LSP のホストへの書きを、純正のファームの 0x2711f8 と同じやり方で (割り込みを止め、
;      0x5c0003 のビット 0 が消えて、データ 0x5c0004 / 03 / 02、番地 0x5c0001 / 00 - 番地の下位バイトで確定する)。返事 30 7F 0D。
;      (第 85 回: LSP の試しのプログラム、tools/firmware/sc8850_lspprobe.py。)
lspwrite:   stc     sr,r8
            mov     r8,r0
            or      #0xf0,r0
            ldc     r0,sr
            mov.l   #LSP_HOST,r9
lw_l:       cmp/hs  r11,r10
            bt      lw_end
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #2,r1
            mov     r0,r12
            mov.l   #H_GET7,r0
            jsr     @r0
            mov     #4,r1
            mov     r0,r13
            mov.w   #4000,r7
lw_w:       mov.b   @(3,r9),r0
            tst     #1,r0
            bt      lw_go
            dt      r7
            bf      lw_w
lw_go:      mov     r13,r0
            shlr16  r0
            mov.b   r0,@(4,r9)
            mov     r13,r0
            shlr8   r0
            mov.b   r0,@(3,r9)
            mov     r13,r0
            mov.b   r0,@(2,r9)
            mov.w   #0x3fff,r0          ; 番地 0x3fff: 留めた語は設定のレジスター (0x5c0006) へ行く
            cmp/eq  r0,r12
            bf      lw_ad
            mov     #0,r0
            bra     lw_l
            mov.b   r0,@(6,r9)
lw_ad:      mov     r12,r0
            shlr8   r0
            mov.b   r0,@(1,r9)
            mov     r12,r0
            bra     lw_l
            mov.b   r0,@(0,r9)
lw_end:     ldc     r8,sr
            mov.l   #H_RBEG,r0
            jsr     @r0
            mov     #13,r5
            mov.l   #H_SEND,r0
            jmp     @r0
            nop
            .pool

; ---- 30 07 00 [n]: ウォッチドッグで本体をリセットする (フラッシュの更新の後と同じ)。n があれば、先にサブ MCU を n x 100 ms
; リセットに押さえる (ゲート・アレイ 0x6c003a の bit 0 = 0: USB から離れる。抜き差しと同じ長さにする試験、2026-10-18)
reset:      stc     sr,r0
            or      #0xf0,r0
            ldc     r0,sr
            cmp/hs  r11,r10
            bt      rs_wd
            mov.b   @r10,r2
            extu.b  r2,r2
            tst     r2,r2
            bt      rs_wd
            mov.l   #GA_BASE,r5
            mov     #58,r0
            mov.b   @(r0,r5),r3
            mov     #-2,r1
            and     r1,r3
            mov.b   r3,@(r0,r5)
rs_h:       mov.l   #HOLD_100MS,r4
rs_l:       dt      r4
            bf      rs_l
            dt      r2
            bf      rs_h
rs_wd:      mov.l   #WDT_TCSR,r1
            mov.w   #0x5a00,r0
            mov.w   r0,@r1
            mov.l   #WDT_RSTCSR,r1
            mov.w   #0x5a40,r0
            mov.w   r0,@r1
            mov.l   #WDT_TCSR,r1
            mov.w   #0xa560,r0
            mov.w   r0,@r1
rs_hang:    bra     rs_hang
            nop
'''


def diag_code(hl):
    names = dict(H_RBEG=hl['rbeg'], H_PUT7=hl['put7'], H_SEND=hl['send'], H_GET7=hl['get7'])
    code, labels = SA.assemble(DIAG_ORG, _src(DIAG_SRC, names))
    return code, labels


# RAMCODE で DRAM から、割り込みを止めて動く。r8 ブロック、r12 そのフラッシュの番地、r13 試した数。
RAM_SRC = '''
ram:        mov.l   #RSTACK,r15
            mov.l   #VARS,r1            ; 書き込む先 (BEGIN): r14 = フラッシュの始まり
            mov.l   @(20,r1),r0
            mov.l   #FLASH,r14
            mov.w   #WP_BIT,r2
            tst     r0,r0
            bt      r_prog
            mov.l   #DFLASH,r14
            mov.w   #DWP_BIT,r2
r_prog:     mov.l   r2,@(24,r1)         ; WP# のビット (wp_on / wp_off が読む)
@@INIT@@            mov     #0,r8
blk:        mov     r14,r12
            mov     r8,r0
            shll16  r0
            add     r0,r12
            mov     r12,r1              ; ブロックを BUF へ
            mov.l   #BUF,r2
            mov.w   #16384,r3
cpy:        mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      cpy
            mov.l   #VARS,r1            ; そのレコード
            mov.l   @(4,r1),r9
            mov.l   #STAGE,r10
            mov     #0,r11
ap:         tst     r9,r9
            bt      apd
            mov.l   @r10,r4
            mov.l   @(4,r10),r5
            mov     r10,r6
            add     #8,r6
            mov     r4,r0
            shlr16  r0
            cmp/eq  r8,r0
            bf      apn
            mov     #1,r11
            mov.l   #BUF,r7
            extu.w  r4,r0
            add     r0,r7
            mov     r5,r3
apb:        mov.b   @r6+,r0
            mov.b   r0,@r7
            add     #1,r7
            dt      r3
            bf      apb
apn:        mov     r5,r0
            add     #3,r0
            mov     #-4,r1
            and     r1,r0
            add     #8,r0
            add     r0,r10
            bra     ap
            add     #-1,r9
apd:        tst     r11,r11
            bt      nextblk
            bsr     same
            nop
            bt      nextblk
            mov     #3,r13
try:        bsr     erase
            nop
            bsr     prog
            nop
            bsr     same
            nop
            bt      nextblk
            dt      r13
            bf      try
@@FAIL@@nextblk:    add     #1,r8
@@BAR@@            bsr     nblk
            nop
            cmp/hs  r0,r8
            bt      fin
            bra     blk
            nop
fin:        mov     #0,r8               ; 全てのブロックに鍵をかけ直す (ブート ROM の 0x1d4c)
lk:         mov     r14,r12
            mov     r8,r0
            shll16  r0
            add     r0,r12
            bsr     wp_on
            nop
            mov     #0x60,r0
            mov.w   r0,@r12
            mov     #0x01,r0
            mov.w   r0,@r12
            bsr     poll
            mov     r12,r1
            bsr     done
            mov     r12,r1
            bsr     wp_off
            nop
            add     #1,r8
            bsr     nblk
            nop
            cmp/hs  r0,r8
            bf      lk
@@FINISH@@hang:       bra     hang
            nop
            .pool

; ---- r0 = ブロックの数 (プログラム ROM 16、データ ROM 32)
nblk:       mov.l   #VARS,r1
            mov.l   @(20,r1),r0
            tst     r0,r0
            bt/s    nb_p
            mov     #16,r0
            mov     #32,r0
nb_p:       rts
            nop

; ---- T = BUF が r12 のブロックと等しい。r0-r3 を使う
same:       mov     r12,r1
            mov.l   #BUF,r2
            mov.w   #16384,r3
sm:         mov.l   @r1+,r0
            mov.l   @r2+,r7
            cmp/eq  r7,r0
            bf      sm_no
            dt      r3
            bf      sm
            rts
            sett
sm_no:      rts
            clrt

; ---- 鍵のビットを消し、その後に r12 のブロックを消す
erase:      sts.l   pr,@-r15
            bsr     wp_on
            nop
            mov     #0x60,r0
            mov.w   r0,@r12
            mov.w   #0xd0,r0
            mov.w   r0,@r12
            bsr     poll
            mov     r12,r1
            bsr     done
            mov     r12,r1
            bsr     wp_off
            nop
            bsr     wp_on
            nop
            mov     #0x70,r0
            mov.w   r0,@r12
            bsr     poll
            mov     r12,r1
            mov     #0x20,r0
            mov.w   r0,@r12
            mov.w   #0xd0,r0
            mov.w   r0,@r12
            bsr     poll
            mov     r12,r1
            bsr     done
            mov     r12,r1
            bsr     wp_off
            nop
            lds.l   @r15+,pr
            rts
            nop

; ---- BUF の FFFF でない語を r12 のブロックへ書く
prog:       sts.l   pr,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov     r12,r9
            mov.l   #BUF,r10
            mov.l   #32768,r11
pw:         mov.w   @r10+,r0
            extu.w  r0,r0
            mov.w   #0xffff,r2
            extu.w  r2,r2
            cmp/eq  r2,r0
            bt      pw_next
            mov     #0x40,r2
            mov.w   r2,@r9
            mov.w   r0,@r9
            bsr     poll
            mov     r9,r1
            bsr     done
            mov     r9,r1
pw_next:    add     #2,r9
            dt      r11
            bf      pw
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            lds.l   @r15+,pr
            rts
            nop

; ---- r1 = フラッシュの番地: 状態の準備のビットを待つ (限りあり)。r0、r2 を使う
poll:       mov.l   #0x4000000,r2
pl:         mov.w   @r1,r0
            tst     #0x80,r0
            bf      pl_ok
            dt      r2
            bf      pl
pl_ok:      rts
            nop

; ---- r1 = フラッシュの番地: エラーのビットの後に状態を消し、配列の読みへ戻る
done:       mov.w   @r1,r0
            tst     #0x3a,r0
            bt      dn_ok
            mov     #0x50,r0
            mov.w   r0,@r1
dn_ok:      mov.w   #0xff,r0
            rts
            mov.w   r0,@r1

wp_on:      mov.l   #VARS,r1
            mov.l   @(24,r1),r2         ; 書き込む先の WP# のビット
            mov.l   #PEDR,r1
            mov.w   @r1,r0
            or      r2,r0
            rts
            mov.w   r0,@r1

wp_off:     mov.l   #VARS,r1
            mov.l   @(24,r1),r2
            mov.l   #PEDR,r1
            mov.w   @r1,r0
            not     r2,r2
            and     r2,r0
            rts
            mov.w   r0,@r1
@@SUBS@@            .pool
'''


# 書き換えの画面 (2026-12-19、sc8850_flashscreen.py): COMMIT の初めに 3 枚 (書き換え中・完了・失敗) をフラッシュの SCREENS から
# RAM の SCRBUF へ写し (この時点ではまだフラッシュを読める)、内蔵 ROM の液晶の関数で「書き換え中」を出す。ブロックを 1 つ終える
# たびに進み具合の棒を VRAM へ直に描く。どれかのブロックが 3 回書いても合わなければ VARS+28 を立て、終わりに「失敗」を出して止まる
# (Build 系列も再起動しない)。合えば「完了」(Build 系列は約 1 秒見せてから再起動)。内蔵 ROM はフラッシュと別なので消去中も呼べる
SCREENS = 0x2d6100              # 3 x 1280 バイト = 0x2d6100〜0x2d7000 (notefix 0x2d6000- の後ろ、ringclear の試し 0x2d7000- の前。純正・開発版・汎用版のどれも 0xff)。
                                # 0x2e0000〜0x2effff はユーザー・メモリー (設定を保存するとファームが消して書く) なので使えない (2026-12-19 に一度置いて、エミュの初期化で消えた)
SCRBUF = 0x107c000              # RAMCODE の中、書き込み部の後ろ
SCR_OK, SCR_NG = SCRBUF + 1280, SCRBUF + 2560
# 転送中・吸い出し中の画面 (2026-12-19、sc8850_xferscreen.py): VARS+32 = 画面の印 (0 なし / 1 転送 / 2 吸い出し)、+36 = 全体の記録の数
# (BEGIN のデータの 2〜4 バイト目、送り手が付ける)、+40 = 最後に受け取った時刻 (内蔵 ROM のミリ秒)
XMODE = VARS + 32
XS_FLUSH = 0x2b4200             # sc8850_xferscreen.ORG (液晶への転送の前のフック。吸い出しの前に直に呼んで画面を出す)
X_TICK, X_DIRTY = 0xfffff004, 0x105eeec
LCD_CMD, LCD_DAT = 0x3740, 0x374c   # 内蔵 ROM: SED1335 へ命令 1 バイト / データ 1 バイト (r4)
BARADDR = 0x1000 + 44 * 20 + 6  # 棒の中身の左上 (VRAM、sc8850_flashscreen の BAR_X0 / BAR_Y0)

SCREEN_INIT = """            bsr     scrinit
            nop
"""
SCREEN_FAIL = """            mov.l   #VARS,r1            ; 3 回とも合わなかった
            mov     #1,r0
            mov.l   r0,@(28,r1)
"""
SCREEN_BAR = """            bsr     bar
            nop
"""
SCREEN_SUBS = """
; ---- 画面: 3 枚を RAM へ写し、液晶を初期化して「書き換え中」を出す
scrinit:    sts.l   pr,@-r15
            mov.l   #SCREENS,r1
            mov.l   #SCRBUF,r2
            mov.w   #960,r3
si_c:       mov.l   @r1+,r0
            mov.l   r0,@r2
            add     #4,r2
            dt      r3
            bf      si_c
            mov.l   #VARS,r1
            mov     #0,r0
            mov.l   r0,@(28,r1)
            mov.l   #BOOT_LCD_INIT,r0
            jsr     @r0
            nop
            mov.l   #BOOT_LCD_TEXT,r0   ; 汎用版の終わりの表示と同じ手順 (文字の面を空ける)
            jsr     @r0
            nop
            mov.l   #SCRBUF,r4
            bsr     show
            nop
            mov     #0,r8               ; 棒は転送の続きの 32 ドットから
            bsr     bar
            nop
            lds.l   @r15+,pr
            rts
            nop

; ---- r4 = 1280 バイトの画面を VRAM 0x1000 から送る
show:       sts.l   pr,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov.l   r13,@-r15
            mov     r4,r9
            mov.l   #LCD_CMD,r10
            mov.l   #LCD_DAT,r11
            jsr     @r10                ; CSRW 0x1000
            mov     #0x46,r4
            jsr     @r11
            mov     #0,r4
            jsr     @r11
            mov     #0x10,r4
            jsr     @r10                ; MWRITE
            mov     #0x42,r4
            mov.w   #1280,r13
sh_l:       mov.b   @r9+,r4
            jsr     @r11
            extu.b  r4,r4
            dt      r13
            bf      sh_l
            mov.l   @r15+,r13
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            lds.l   @r15+,pr
            rts
            nop

; ---- 進み具合の棒: r8 ブロックを終えた → 32 + r8 x 32 / ブロックの数 ドットを塗る (8 行)
bar:        sts.l   pr,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov.l   r12,@-r15
            mov.l   r13,@-r15
            mov.l   r14,@-r15
            bsr     nblk
            nop
            mov     r8,r9
            shll    r9                  ; 16 ブロック: 2 ドットずつ (転送の 0〜32 の続きに 32〜64)
            cmp/eq  #32,r0
            bf      b_16
            shlr    r9                  ; 32 ブロック: 1 ドットずつ
b_16:       add     #32,r9
            mov.l   #LCD_CMD,r10
            mov.l   #LCD_DAT,r11
            mov.w   #BARADDR,r12
            mov     #8,r13
b_row:      jsr     @r10                ; CSRW この行の棒の左端
            mov     #0x46,r4
            jsr     @r11
            extu.b  r12,r4
            mov     r12,r4
            jsr     @r11
            shlr8   r4
            jsr     @r10                ; MWRITE
            mov     #0x42,r4
            mov     r9,r14
b_byte:     mov     #8,r0
            cmp/ge  r0,r14
            bf      b_part
            mov     #-1,r4
            jsr     @r11
            extu.b  r4,r4
            bra     b_byte
            add     #-8,r14
b_part:     tst     r14,r14
            bt      b_next
            mov     #0,r0               ; 端の 1 バイト: 左から r14 ドット
b_pl:       shlr    r0
            or      #0x80,r0
            dt      r14
            bf      b_pl
            jsr     @r11
            mov     r0,r4
b_next:     add     #20,r12
            dt      r13
            bf      b_row
            mov.l   @r15+,r14
            mov.l   @r15+,r13
            mov.l   @r15+,r12
            mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            lds.l   @r15+,pr
            rts
            nop
"""
FINISH_SCREEN_HALT = """            mov.l   #VARS,r1            ; 汎用版の形: 「完了」か「失敗」を出して止まる
            mov.l   @(28,r1),r0
            mov.l   #SCR_OK,r4
            tst     r0,r0
            bt      f_show
            mov.l   #SCR_NG,r4
f_show:     bsr     show
            nop
"""
FINISH_SCREEN_REBOOT_HEAD = """            mov.l   #VARS,r1            ; Build 系列: 失敗なら「失敗」を出して止まる (壊れた像で再起動しない)
            mov.l   @(28,r1),r0
            tst     r0,r0
            bt      f_ok
            mov.l   #SCR_NG,r4
            bsr     show
            nop
            bra     hang
            nop
f_ok:       mov.l   #SCR_OK,r4          ; 「完了」を約 1 秒見せてから再起動
            bsr     show
            nop
            mov.l   #0x800000,r1
f_w:        dt      r1
            bf      f_w
"""


def _screen_src(src, screen):
    """画面の差し込み (screen = False なら印を消すだけ: 2026-12-19 より前の書き込み部とバイト単位で同じ)"""
    parts = dict(INIT=SCREEN_INIT, FAIL=SCREEN_FAIL, BAR=SCREEN_BAR, SUBS=SCREEN_SUBS)
    for k, v in parts.items():
        src = src.replace(f'@@{k}@@', v if screen else '')
    return src


def _src(text, extra=None):
    names = dict(globals(), **(extra or {}))
    return re.sub(r'#([A-Z][A-Z0-9_]+)', lambda m: '#' + hex(names[m.group(1)]), text)


# 書き込み部の終わり方 (2026-10-18): 汎用版 (改造のない本体) は表示して止まる、Build 系列 (開発機、IC4 の RESET と GP0 の間に
# ショットキー・ダイオードを足してある) はウォッチドッグで再起動する。ダイオードで GP0 (起動 ROM がリセット直後に 0、ファームが
# サブ MCU への送り込みの直前に 1) が M37640 の本当のリセットになり、再起動の後も USB が戻る (local/builds/build77/README.md)。
FINISH_HALT = """            mov.l   #BOOT_LCD_INIT,r0   ; ウォッチドッグで再起動しない (2026-10-18): USB のサブ MCU は INT0 でローダーへ跳ぶだけで
            jsr     @r0                 ; 本当のリセットにならず、3〜4 割で USB が戻らない (local/builds/build75/README.md)。
            nop                         ; 内蔵 ROM の書き換えモードと同じ手順 (画面の初期化 → 文字の画面) で「電源を入れ直す」よう出して止まる
            mov.l   #BOOT_LCD_TEXT,r0
            jsr     @r0
            nop
            mov.l   #BOOT_PRINT,r14
            mov     #0,r4
            mov     #0,r5
            mov.l   #MSG0,r6
            jsr     @r14
            nop
            mov     #0,r4
            mov     #2,r5
            mov.l   #BOOT_COMPLETE,r6
            jsr     @r14
            nop
            mov     #0,r4
            mov     #4,r5
            mov.l   #MSG1,r6
            jsr     @r14
            nop
            mov     #0,r4
            mov     #5,r5
            mov.l   #MSG2,r6
            jsr     @r14
            nop
"""
FINISH_REBOOT = """            mov.l   #WDT_TCSR,r1        ; ウォッチドッグのリセット: TCNT 0、RSTE、ウォッチドッグのモード、phi/2
            mov.w   #0x5a00,r0
            mov.w   r0,@r1
            mov.l   #WDT_RSTCSR,r1
            mov.w   #0x5a40,r0
            mov.w   r0,@r1
            mov.l   #WDT_TCSR,r1
            mov.w   #0xa560,r0
            mov.w   r0,@r1
"""

FINISH_SCREEN_REBOOT = FINISH_SCREEN_REBOOT_HEAD + FINISH_REBOOT

# 書き込みの後の表示 (内蔵 ROM の関数: 0x24c4 画面の初期化 (起動と同じ、SED1335 を 8 ドット幅・1 行 20 文字に、ロゴも描く)、0x382e 文字の画面へ、0x2470 r4 桁 / r5 行 / r6 文字列、0x17ec "* Update complete! *")
BOOT_LCD_INIT, BOOT_LCD_TEXT, BOOT_PRINT, BOOT_COMPLETE = 0x24c4, 0x382e, 0x2470, 0x17ec
DONE_MSGS = [b'USB Update', b'Turn the power off', b'and on again.']


def ram_code(reboot=False, screen=False):
    """書き込み部 (DRAM で動く)。reboot なら最後にウォッチドッグで再起動 (Build 系列)、でなければ表示して止まり、表示の文字列を後ろに置く (汎用版)。
    screen なら書き換えの画面つき (2026-12-19): 文字列は使わず、SCREENS の 3 枚を出す"""
    if screen:
        src = _screen_src(RAM_SRC, True).replace('@@FINISH@@', FINISH_SCREEN_REBOOT if reboot else FINISH_SCREEN_HALT)
        code, _ = SA.assemble(RAMCODE, _src(src))
        assert RAMCODE + len(code) <= SCRBUF
        return code + b'\x09\x00' * ((-len(code)) % 4 // 2)
    if reboot:
        code, _ = SA.assemble(RAMCODE, _src(_screen_src(RAM_SRC, False).replace('@@FINISH@@', FINISH_REBOOT)))
        assert RAMCODE + len(code) <= RAMCODE_END
        return code + b'\x09\x00' * ((-len(code)) % 4 // 2)
    src = _screen_src(RAM_SRC, False).replace('@@FINISH@@', FINISH_HALT)
    probe, _ = SA.assemble(RAMCODE, _src(src, dict(MSG0=0x7ffffff0, MSG1=0x7ffffff4, MSG2=0x7ffffff8)))
    at, addrs, tail = RAMCODE + len(probe) + (-len(probe)) % 4, [], b''
    for m in DONE_MSGS:
        addrs.append(at + len(tail))
        tail += m + b'\0'
        tail += b'\0' * ((-len(tail)) % 4)
    code, _ = SA.assemble(RAMCODE, _src(src, dict(MSG0=addrs[0], MSG1=addrs[1], MSG2=addrs[2])))
    assert len(code) == len(probe)
    code = code + b'\x09\x00' * ((-len(code)) % 4 // 2) + tail
    assert RAMCODE + len(code) <= RAMCODE_END
    return code


DIAG_READ = DIAG_PEEK = DIAG_POKE = DIAG_RESET = DIAG_LSP = DIAG_LSPW = None   # 下で置く: DIAG_SRC の `dread` の番地 (係のラベルの値に依らない)


# 汎用版 (sc8850_build_custom.py --generic) が残す命令: BEGIN / STORE / STATUS / HASH / COMMIT (書き換えだけ)。
# BENCH・DIAG・PEEK / POKE・LSP の読み書き (解析の道具用) と METER / COUNTS (8850SEQ 用) の振り分けと本体、起動計時のフックは入れない。
GENERIC_CMDS = (0, 1, 2, 3, 4)


def handler_src(generic=False, romdump=False, screen=False):
    """振り分けの源。generic なら GENERIC_CMDS 以外の命令の比較と踏み台を消す (知らない命令は今までどおり out へ)。
    romdump なら命令 16 (ROM の吸い出し、tools/custom/sc8850_romdump.py) を DUMP_CMD へ渡す比較と踏み台を足す。
    screen なら転送中・吸い出し中の画面の印を立てる (2026-12-19、sc8850_xferscreen.py)"""
    src = _generic_src() if generic else HANDLER_SRC
    if romdump:
        src, k = re.subn(r'(\n *bra +out\n *nop\n)(c_)', r'\n            cmp/eq  #16,r0\n            bt      c_dump_j\1'
                         r'c_dump_j:   mov.l   #DUMP_CMD,r0\n            jmp     @r0\n            nop\n\2', src, count=1)
        assert k == 1
    if screen:
        src = _xscreen_src(src, romdump)
    return src


X_BEGIN = """            mov     #0,r3               ; 転送の画面: 全体の記録の数 (データの 2〜4 バイト目、無ければ 0 = 画面なし)
            mov     r11,r1
            sub     r10,r1
            mov     #4,r2
            cmp/ge  r2,r1
            bf      bg_nt
            mov     r10,r1
            add     #1,r1
            mov.b   @r1+,r3
            shll8   r3
            shlr    r3
            mov.b   @r1+,r0
            or      r0,r3
            shll8   r3
            shlr    r3
            mov.b   @r1+,r0
            or      r0,r3
bg_nt:      mov.l   r3,@(36,r8)
            mov     r3,r0
            tst     r0,r0
            movt    r0
            xor     #1,r0
            mov.l   r0,@(32,r8)
            bsr     x_touch
            nop
"""
X_TOUCH = """
; ---- 画面の時刻と再描画の印 (r0, r1)
x_touch:    mov.l   #X_TICK,r0
            mov.l   @r0,r0
            mov.l   r0,@(40,r8)
            mov.l   #X_DIRTY,r1
            mov     #1,r0
            rts
            mov.w   r0,@r1
"""
X_STATUS = """c_status:   mov.l   @(16,r8),r0         ; 誤りがあれば転送の画面を下ろす
            tst     r0,r0
            bt      cs_go
            mov     #0,r0
            mov.l   r0,@(32,r8)
            bsr     x_touch
            nop
cs_go:      mov     #2,r5
"""
X_DUMP = """c_dump_j:   mov     #2,r0               ; 吸い出しの画面: 印を立て、フックを直に呼んで出す (命令の間はファームの転送が動かない)
            mov.l   r0,@(32,r8)
            bsr     x_touch
            nop
            mov.l   r4,@-r15
            mov.l   #XS_FLUSH,r0
            jsr     @r0
            nop
            mov.l   @r15+,r4
            mov.l   #DUMP_CMD,r0
"""


def _xscreen_src(src, romdump):
    def sub(old, new):
        nonlocal src
        assert src.count(old) == 1, old
        src = src.replace(old, new)
    sub("bg_dev:     mov.l   r1,@(20,r8)\n", "bg_dev:     mov.l   r1,@(20,r8)\n" + X_BEGIN)
    sub("""            mov.l   r0,@(12,r8)
            bra     out
            nop
st_err:""", """            mov.l   r0,@(12,r8)
            bsr     x_touch
            nop
            bra     out
            nop
st_err:""")
    sub("c_status:   mov     #2,r5\n", X_STATUS)
    sub("\n; ---- HASH\n", X_TOUCH + "\n; ---- HASH\n")
    if romdump:
        sub("c_dump_j:   mov.l   #DUMP_CMD,r0\n", X_DUMP)
    return src


def _generic_src():
    src = HANDLER_SRC
    for n, lab in ((5, 'bench'), (6, 'diag'), (7, 'reset'), (10, 'peek'), (11, 'poke'), (12, 'lsp'), (13, 'lspw'),
                   (14, 'mtr'), (15, 'mtr'), (17, 'map')):
        src, k = re.subn(rf'\n *cmp/eq +#{n},r0\n *bt +c_{lab}_j(?=\n)', '', src)
        assert k == 1, (n, lab)
    src, k = re.subn(r'\nc_(mtr|diag|reset|peek|poke|lsp|lspw|bench|map)_j:.*\n.*\n.*(?=\n)', '', src)
    assert k == 9 and not re.search(r'DIAG_|BENCH_|METER_CMD|MAPCAP_CMD', src)
    return src


def build(generic=False, romdump=False, screen=None):
    """(フラッシュのコード: 係 + 書き込み係の像, 係のラベル)。書き込み部は Build 系列なら再起動、汎用版なら表示して止まる。
    screen (書き換えの画面) は省くと開発版だけ (汎用版への反映は後で、2026-12-19)"""
    screen = (not generic) if screen is None else screen
    ram = ram_code(reboot=not generic, screen=screen)
    global DIAG_READ, DIAG_PEEK, DIAG_POKE, DIAG_RESET, DIAG_LSP, DIAG_LSPW
    if DIAG_READ is None and not generic:       # 入口の番地は、それが読むリテラルの値に依らない
        dl = diag_code(dict(rbeg=0x7ffffff0, put7=0x7ffffff4, send=0x7ffffff8, get7=0x7ffffffc))[1]
        DIAG_READ, DIAG_PEEK, DIAG_POKE, DIAG_RESET, DIAG_LSP, DIAG_LSPW = dl['dread'], dl['peek'], dl['poke'], dl['reset'], dl['lspdump'], dl['lspwrite']
    hsrc = handler_src(generic, romdump, screen)
    probe, _ = SA.assemble(ORG, _src(hsrc, dict(RAMIMG=0x7ffffff0, RAMLONGS=0x7ffffff4)))
    ramimg = (ORG + len(probe) + 3) & ~3
    code, labels = SA.assemble(ORG, _src(hsrc, dict(RAMIMG=ramimg, RAMLONGS=len(ram) // 4)))
    assert len(code) == len(probe)
    code = code + b'\x00\x09' * ((ramimg - ORG - len(code)) // 2) + ram
    assert ORG + len(code) <= LIMIT
    return code, labels


def image_patches(img=None, generic=False, romdump=False, screen=None):
    """screen (書き換えの画面) は省くと開発版だけ (汎用版への反映は後で、2026-12-19)"""
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    screen = (not generic) if screen is None else screen
    code, labels = build(generic, romdump, screen)
    assert labels['entry'] == ENTRY
    assert all(b == 0xff for b in img[ORG - BASE:ORG - BASE + len(code)]), 'usbflash area not free'
    scr = []
    if screen:
        import sc8850_flashscreen as FS
        data = b''.join(FS.screens(open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()))
        assert len(data) == 3 * 1280 and SCREENS + len(data) <= 0x2d7000
        assert all(b == 0xff for b in img[SCREENS - BASE:SCREENS - BASE + len(data)]), 'screen area not free'
        scr = [(SCREENS - BASE, data)]
    if generic:                 # 汎用版: 書き換えの命令だけ (BENCH / DIAG の領域と起動のリテラルは純正のまま)
        return [(ORG - BASE, code)] + scr
    dcode, dlabels = diag_code(labels)
    assert (dlabels['dread'], dlabels['peek'], dlabels['poke'], dlabels['reset'], dlabels['lspdump'], dlabels['lspwrite']) == (DIAG_READ, DIAG_PEEK, DIAG_POKE, DIAG_RESET, DIAG_LSP, DIAG_LSPW)
    assert DIAG_ORG + len(dcode) <= LIMIT
    assert img[BOOT_POOL - BASE:BOOT_POOL - BASE + 4] == BOOT_FN.to_bytes(4, 'big'), 'boot transfer literal moved'
    out = [(ORG - BASE, code)] + [(a - BASE, d) for a, d in bench_code(labels)] + [(DIAG_ORG - BASE, dcode),
          (BOOT_POOL - BASE, dlabels['boot'].to_bytes(4, 'big'))]
    for o, d in out[1:-1]:
        assert all(b == 0xff for b in img[o:o + len(d)]), 'bench / diag area not free'
    return out + scr


# 今の源からは同じバイトに組めない、過去の開発版の書き込み部 (0x2dc000〜0x2dd000 の SHA-1): 画面の初版 (Build 0174 / 0175、2026-12-19)
OLD_WRITERS = {'7997596a315ca3756ed89f8624689d86771a28df', '7997596a315ca3756ed89f8624689d86771a28df'}


def present(img):
    """この書き込み係を載せた像なら True (実機で USB の更新に要るもの): 完全なものか汎用版のもの。"""
    import hashlib
    if hashlib.sha1(img[ORG - BASE:ORG - BASE + 0x1000]).hexdigest() in OLD_WRITERS:
        return True
    for generic, romdump, screen in [(g, r, c) for g in (False, True) for r in (False, True) for c in (False, True)]:
        if True:
            code, _ = build(generic, romdump, screen)
            if img[ORG - BASE:ORG - BASE + len(code)] == code:
                return True
            # tcbmove (Build 0173 から) は SCRX の TCB を動かし、ここの FLAGOBJ の定数も新しい番地へ直す (2026-12-19)
            for moved in (0x107f644,):
                alt = code.replace(FLAGOBJ.to_bytes(4, 'big'), moved.to_bytes(4, 'big'))
                if alt != code and img[ORG - BASE:ORG - BASE + len(alt)] == alt:
                    return True
    return False


if __name__ == '__main__':
    for off, data in image_patches():
        for k in range(0, len(data), 64):
            print(f'progpatch {off + k:x} ' + ' '.join(f'{b:02x}' for b in data[k:k + 64]))
