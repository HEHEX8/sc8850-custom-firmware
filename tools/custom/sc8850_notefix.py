#!/usr/bin/env python3
"""ボイスの奪い取りでの固まりの修正 (バグ #30、第 65 回): 奪い取りのあと、パートの今の音が宙に浮く。

ファームはパートの枠 (0x450 B、基点 *(0x1052850)) ごとに、鳴っている音の並び (+0x254 が最新 ... +0x258 が
最古、つなぎ +16 / +20) と、+0x26c の「今の音」のポインターを持つ: 鍵がいちばん低い音 (0x654e。同じなら
新しい音)。音を放すとき (内蔵 ROM 0x66c4、ボイスの解放 0x65e4 から) それが今の音なら、0x66c4 は
残った音から鍵のいちばん低いものを選ぶ: `mov #127,r5` ... `cmp/ge r5,key ; bt skip`。だから鍵 127 の音は決して
選ばれず、鍵 127 の音しか残らないと、+0x26c は放した音を指したままになる。その節点はほかの
パートの音に使い回され、また放され ... そしてボイスを奪う処理 0x7258 は、穏当に奪えるものがなくなると、今の
音のボイスを末尾のポインター +4 から null の確かめなしに止める (0x73cc-0x73fe): 放した節点ではこれは kill(NULL) になる。
0xf534 は内蔵 ROM のバイト 0 をボイス番号として取り、0x65e4 は NULL をボイスの空きの並びへ積み、続く取り出しは
内蔵 ROM をボイスの構造体のように辿り、SH は割り込みを止めたまま並び・読み戻しの繰り返しのどれかで
終わる: 音源が固まる (鍵 127 の音を含むブラック MIDI。SC8850_Analysis docs/解析記録.md 第 65 回)。

内蔵 ROM は変えられないが、0x7258 がその最後の手段に至るのは、フラッシュの表 0x200400 / 0x20040c / 0x200418
(枠の種類ごとに 3 項目。1 つの表の項目はどれも同じ内蔵 ROM の関数 0x74aa / 0x756e / 0x7808) を通して r4 = 枠で
候補の探しを呼んだ直後だけ。表を 3 つの stub へ向け直す。stub はまず枠の今の音を直す: 放した節点 (末尾のボイス +4 = 0)
か、ほかの枠の持つ音 (+12 != 枠) を指すポインターは、枠自身の並びの鍵のいちばん低い音 (鍵 127 も含む)、並びが
空なら 0 に置き換える。そのあと純正の関数へ跳ぶ。今の音が 0 なら 0x7258 は最後の手段を飛ばし (0x73d0)、直した
音なら正しいパートの生きた音を奪う。普通の曲では直しは一度も働かない (XP への書き込みは同じ)。

    local/venv/bin/python tools/custom/sc8850_notefix.py            (パッチを xptrace の progpatch の行で出す)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sh2asm as SA  # noqa: E402

BASE = 0x200000
STUB = 0x2d6000                              # 空いたプログラムのフラッシュ (bitmapfx 0x2d2000-、usbfast 0x2d5000-)
TABLES = {0x200400: 0x74aa, 0x20040c: 0x756e, 0x200418: 0x7808}   # 表 -> 3 項目すべてにある純正の関数
SLOT_CURRENT, SLOT_NEWEST = 0x26c, 0x254
NOTE_TAIL, NOTE_OWNER, NOTE_NEXT, NOTE_KEY = 4, 12, 16, 30

SRC = """
; 2026-10-21: 入り口ごとに 1 本のまっすぐな塊。よくある場合は分岐を取らず (この CPU では取った bt / bf は
; 読み込みの 1 行ぶんかかる) bra もない: 奪い取りの間、stub は 1 音に約 150 回走る (0x7258 の枠ごとの候補の探し)
e0:     mov.l   #0x74aa,r3
        mov.w   #0x26c,r0           ; r4 = 枠: その今の音
        mov.l   @(r0,r4),r1
        tst     r1,r1
        bt      go0
        mov.l   @(12,r1),r2         ; この枠が持ち ...
        cmp/eq  r4,r2
        bf      resel
        mov.l   @(4,r1),r2          ; ... まだボイスを持つ: することはない
        tst     r2,r2
        bt      resel
go0:    jmp     @r3
        nop
e1:     mov.l   #0x756e,r3
        mov.w   #0x26c,r0
        mov.l   @(r0,r4),r1
        tst     r1,r1
        bt      go1
        mov.l   @(12,r1),r2
        cmp/eq  r4,r2
        bf      resel
        mov.l   @(4,r1),r2
        tst     r2,r2
        bt      resel
go1:    jmp     @r3
        nop
e2:     mov.l   #0x7808,r3
        mov.w   #0x26c,r0
        mov.l   @(r0,r4),r1
        tst     r1,r1
        bt      go2
        mov.l   @(12,r1),r2
        cmp/eq  r4,r2
        bf      resel
        mov.l   @(4,r1),r2
        tst     r2,r2
        bt      resel
go2:    jmp     @r3
        nop
resel:  mov.w   #0x254,r0           ; 枠の音の鍵のいちばん低いもの (鍵 127 も含む)、なければなし
        mov.l   @(r0,r4),r1
        mov     #0,r2
        mov.w   #128,r6
loop:   tst     r1,r1
        bt      store
        mov     #30,r0
        mov.b   @(r0,r1),r0
        cmp/ge  r6,r0
        bt      next
        mov     r0,r6
        mov     r1,r2
next:   mov.l   @(16,r1),r1
        bra     loop
        nop
store:  mov.w   #0x26c,r0
        mov.l   r2,@(r0,r4)
        jmp     @r3
        nop
"""


def stub():
    code, labels = SA.assemble(STUB, SRC)
    return code, labels


def image_patches(img=None):
    code, labels = stub()
    out = [(STUB - BASE, code)]
    entries = [labels['e0'], labels['e1'], labels['e2']]
    for (table, fn), entry in zip(sorted(TABLES.items()), entries):
        if img is not None:
            assert img[table - BASE:table - BASE + 12] == fn.to_bytes(4, 'big') * 3, f'表 {table:x} が変わっている'
        out.append((table - BASE, entry.to_bytes(4, 'big') * 3))
    return out


if __name__ == '__main__':
    for off, data in image_patches():
        print(f'progpatch {BASE + off:x} ' + ' '.join(f'{b:02x}' for b in data))
