#!/usr/bin/env python3
"""パネルを使っている間も、隠れた XG モードを保つ。

XG モード (XG System On。旗の語 RAM 0x1052ca0 = 1、全パートがマップ 119) で、ファームはパネルを触るとどれでも XG を抜ける。
道は 2 つ:
  1. キーの処理: 0x290586 が「XG モードか」を聞き (0x272c56 -> 0x21d622)、そうなら 0x29055a を呼ぶ。これはモードの
     パラメーター (仮のパラメーター 913) をかけ直すので GS にリセットされる。直し: その呼び出し (0x290594 の BSR) -> NOP。
  2. 値の編集 (INC、ダイヤル、MUTE / SOLO、INST MAP): パネルは仮の MIDI 入力を通して自分に Roland の DT1 を送る
     (自前の SysEx のバッファーの輪 0x101fc04.. (USB) / 0x101fc94.. (DIN)。本物の入力 USB A-D 0x101f604 / f784 / f904 / fa84、
     DIN IN1 0x101fb14、IN2 0x101f994 のどれよりも上)。SysEx の振り分け 0x21d628 は、Roland のメッセージならどれでも「GS へ切り替え」と
     扱う (旗を消す、0x207f88 (0))。直し: この枝が最初に呼ぶ関数ポインター RAM 0x100055c (0x20461c、起動時に定数 0x2042d4 から入る) を
     stub へ向ける。stub は、その枝から (戻り先 0x21d654) XG モードで、パネルのバッファーにあるメッセージ (R13 = メッセージ、
     0x101fc00 <= R13 < 0x1020400) について呼ばれたら、メッセージを Roland の処理 0x20a83e へ渡し (GS モードと同じく)、
     モードの切り替えを飛ばして振り分けの共通の出口 0x21d6a8 へ戻る。それ以外は元の関数へそのまま跳ぶ。
Roland の処理が戻った後、振り分けのいまの表の項目 (0x1052cb0) を、種類 4 (バイトのループなし) の 12 バイトの項目に替える:
純正のコードは、前の XG のメッセージの処理に番地 0 からの ROM のバイトを食わせてしまう (00 00 20 の後に c0 で終わる。
純正では害がないが、XG -> GS の橋渡しの刻み器 (stepper) があると命取り)。2026-10-22 から (Build 0134): 外から届く Roland の SysEx も、明示的なリセット (GS リセット 40 00 7F、システム・モード
00 00 7F) のとき以外は XG のまま GS の処理へ渡す (それまでは純正どおり、どの DT1 / RQ1 でも XG を抜けて GS リセットされ、そのメッセージは捨てられた)。
GS モードには触らない。

    local/venv/bin/python tools/custom/sc8850_xgkeep.py > patch.txt     (xptrace の progpatch の行)
"""
BASE = 0x200000
STUB = 0x2b5000                 # プログラムのフラッシュの空き (Build 0004 は 0x2b1fff で終わり、速くする改造は 0x2b4000-0x2b41bf を使う)
KEY_BSR = 0x290594
PTR_LITERAL = 0x2042d4
ORIG = 0x20461c
RET_FROM_DISPATCH, DISPATCH_EXIT = 0x21d654, 0x21d6a8
ROLAND_PROC = 0x20a83e          # GS モードの SysEx の処理 (GS モードではポインター 0x10528e0)。待ち行列のいまの項目を読む
XG_FLAG = 0x1052ca0
XG_ENTRY = 0x1052cb0            # XG の振り分けの、番地の上位の表のいまの項目 (+0 種類: 0 = バイトのループ、4 = なし)
ENTRY_NOLOOP = STUB + 0xc0      # stub の後ろの、種類 4 の 12 バイトの項目 (stub は 0xc0 バイト未満)
PANEL_LO, PANEL_HI = 0x101fc00, 0x1020400
# 2026-12-18 (第 118 回、ユーザー: 「実機で効く内容に戻って改良を続ける」): ポインター 0x100055c (元 0x20461c = 0x10527b2 を返すだけ) は
# 振り分けのほかにも 27 か所の定数から呼ばれ、SERV の 1 巡だけで 93 回、差し込みの呼び手の確かめ (約 54 ステート) を払っていた。
# ポインターは元のままにし、振り分けの関数の定数 0x21d7b8 (= 0x100055c、0x21d64c と 0x21d750 が使う) だけを、差し込みの番地を
# 入れたフラッシュの 1 ロング PTR_HOLDER に向ける。0x21d750 からの呼び出しは差し込みが戻り先で見分けて元の関数へ渡す (今までと同じ)
DISPATCH_PTR_LITERAL = 0x21d7b8
PTR_HOLDER = ENTRY_NOLOOP + 12


SRC = '''
; ===== 0x100055c の関数の代わり (Roland の SysEx の振り分け 0x21d64c から呼ばれる)。R13 = メッセージ =====
stub:       mov.l   r1,@-r15
            sts     pr,r0
            mov.l   #RET_FROM_DISPATCH,r1
            cmp/eq  r1,r0
            bf      normal
            mov.l   #XG_FLAG,r1
            mov.w   @r1,r0
            tst     r0,r0
            bt      normal                  ; GS モード: 純正のまま
            mov.l   #PANEL_LO,r1
            cmp/hs  r1,r13
            bf      outside
            mov.l   #PANEL_HI,r1
            cmp/hs  r1,r13
            bf      relay                   ; パネル (と橋渡し) の仮の入力: いつも XG のまま
; 外から: 明示的なリセット (モデル 42 の DT1 で 40 00 7F = GS リセット、00 00 7F = システム・モード) だけ XG を抜ける (2026-10-22 から、ユーザー
; 「明示的なリセットを送ってないのにリセットがかかるのは意図しない動作」)。ほかの DT1 / RQ1 は XG のまま GS の処理へ
outside:    mov.b   @(3,r13),r0
            cmp/eq  #0x42,r0
            bf      relay
            mov.b   @(4,r13),r0
            cmp/eq  #0x12,r0
            bf      relay
            mov.b   @(6,r13),r0
            tst     r0,r0
            bf      relay
            mov.b   @(7,r13),r0
            cmp/eq  #0x7f,r0
            bf      relay
            mov.b   @(5,r13),r0
            cmp/eq  #0x40,r0
            bt      normal
            tst     r0,r0
            bt      normal
relay:      mov.l   @r15+,r1
            mov.l   #ROLAND_PROC,r0
            jsr     @r0                     ; GS の SysEx の処理 (PR は 0x21d6b0 がスタックから戻す)
            nop
            mov.l   #ENTRY_NOLOOP,r1
            mov.l   #XG_ENTRY,r2
            mov.l   r1,@r2                  ; 振り分けのいまの項目を「種類 4 = バイトのループなし」に (前の XG の処理に ROM のバイトを食わせない)
            mov.l   #DISPATCH_EXIT,r0
            jmp     @r0
            nop
normal:     mov.l   @r15+,r1
            mov.l   #ORIG,r0
            jmp     @r0
            nop
            .pool
'''


def stub():
    import sh2asm as SA
    src = SRC
    names = dict(RET_FROM_DISPATCH=RET_FROM_DISPATCH, XG_FLAG=XG_FLAG, PANEL_LO=PANEL_LO, PANEL_HI=PANEL_HI, ROLAND_PROC=ROLAND_PROC,
                 ENTRY_NOLOOP=ENTRY_NOLOOP, XG_ENTRY=XG_ENTRY, DISPATCH_EXIT=DISPATCH_EXIT, ORIG=ORIG)
    for k, v in sorted(names.items(), key=lambda kv: -len(kv[0])):
        src = src.replace('#' + k, '#%d' % v)
    code, _ = SA.assemble(STUB, src)
    return [int.from_bytes(code[i:i + 2], 'big') for i in range(0, len(code), 2)]


def image_patches():
    code = b''.join(x.to_bytes(2, 'big') for x in stub())
    assert len(code) <= ENTRY_NOLOOP - STUB
    return [(KEY_BSR - BASE, bytes([0x00, 0x09])),
            (STUB - BASE, code),
            (ENTRY_NOLOOP - BASE, (4).to_bytes(4, 'big') + b'\x00' * 8),
            (PTR_HOLDER - BASE, STUB.to_bytes(4, 'big')),
            (DISPATCH_PTR_LITERAL - BASE, PTR_HOLDER.to_bytes(4, 'big'))]


def script_lines():
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches()]


if __name__ == '__main__':
    print('\n'.join(script_lines()))
