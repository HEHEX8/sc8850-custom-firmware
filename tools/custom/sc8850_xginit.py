#!/usr/bin/env python3
"""UTIL > INIT の Initialize の一覧に「Initialize XG」を足す (2026-10-23、ユーザー「UTIL > INIT > の Initialize メニューに XG も追加して」)。

純正: 一覧の文字列の表は初期値つきデータ (ROM 0x29d508、起動時に RAM 0x10600b0 へ写す) の 4 語 + 0。一覧の項目数は 0 までの語の数 (0x291b88)、
一覧の描画 (0x291e14) と確認の画面 (0x292054) も同じ表を引く。ENTER の実行 0x2920c0 は選んでいる番号 (0x28fea2) で 0 All / 1 GS / 2 GM1 / 3 GM2 に分かれ、
各項目は「xx Initializing...」を 1 秒出してから (0x2950aa)、初期化のメッセージをパネルの仮の入力に送る (0x28feba、GS は 0x29055a)。4 以上は無限ループ。
直すこと:
  - 5 語 + 0 の表 (TAB、フラッシュ) を置き、表を読む 3 か所の pool 語 (0x291bf8 / 0x291ebc / 0x2920a4) をそこへ
  - 実行の頭で番号を取る pool 語 0x292154 (0x28fea2) を sel へ。4 (XG) なら「XG Initializing...」を 1 秒出し、XG System On (F0 43 10 4C 00 00 7E 00 F7) を
    パネルの仮の入力に送り、0x2920c0 が積んだ r14 / r13 / pr を戻して呼び元へ帰る。ほかの番号はそのまま返して純正の続きへ
一覧は 1 枚に 5 行 (描画 0x29cee8 に渡す行の数は純正で 5。4 にするとページ送りになり 2 枚目が XG だけになった)。
XG モードへは、外から XG System On を受けたときと同じ道で入る (XG の校正の改造の XG On の後始末も走る)。

    local/venv/bin/python tools/custom/sc8850_xginit.py      (progpatch の行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2dae00, 0x2db000            # 空きフラッシュ (XG のドラムの NRPN sc8850_xgnrpn.py 0x2dac00〜0x2dad70 の後ろ、resetfast 0x2db000〜 の前)
TAB_POOLS = (0x291bf8, 0x291ebc, 0x2920a4)  # 表 0x10600b0 を読む pool 語 (一覧の項目数・一覧の描画・確認の画面)
RAM_TAB = 0x10600b0
OLD_STRS = (0x27b764, 0x27b774, 0x27b784, 0x27b794)   # 文字列 Initialize All / GS / GM1 / GM2
SEL_POOL, SELFN = 0x292154, 0x28fea2       # 実行の頭で番号を取る関数の pool 語
SHOW, POST = 0x2950aa, 0x28feba            # 「xx Initializing...」を出す (r4 = 文字列、r5 = ms)、パネルの仮の入力へ送る (r4 = メッセージ、r5 = 長さ、r6 = 0)

SRC = '''
; ===== sel: 0x2920c0 の頭から (0x28fea2 の代わり)。r0 = 選んでいる番号 =====
sel:        sts.l   pr,@-r15
            mov.l   #SELFN,r0
            jsr     @r0
            nop
            lds.l   @r15+,pr
            exts.w  r0,r1
            mov     #4,r2
            cmp/eq  r2,r1
            bt      xg
            rts                             ; 0〜3: 純正の続きへ
            nop
xg:         mov.l   #MSG,r4                 ; 4: XG
            mov.w   #1000,r5
            mov.l   #SHOW,r0
            jsr     @r0
            nop
            mov.l   #XGON,r4
            mov     #9,r5
            mov     #0,r6
            mov.l   #POST,r0
            jsr     @r0
            nop
            lds.l   @r15+,pr                ; 0x2920c0 が積んだ分を戻して、その呼び元へ帰る
            mov.l   @r15+,r13
            rts
            mov.l   @r15+,r14
            .pool
'''


def build():
    code0, _ = SA.assemble(ORG, _sub(SRC, dict(SELFN=SELFN, SHOW=SHOW, POST=POST, MSG=0x7fff0000, XGON=0x7fff0004)))   # 仮の値は別々に (pool は同じ値をまとめる)
    tab = (ORG + len(code0) + 3) // 4 * 4
    strs = tab + 24
    s_item, s_msg, s_xgon = b'Initialize XG\x00', b'XG Initializing...\x00', bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7')
    a_item, a_msg = strs, strs + len(s_item)
    a_xgon = a_msg + len(s_msg)
    code, lab = SA.assemble(ORG, _sub(SRC, dict(SELFN=SELFN, SHOW=SHOW, POST=POST, MSG=a_msg, XGON=a_xgon)))
    assert len(code) == len(code0)
    table = b''.join(a.to_bytes(4, 'big') for a in OLD_STRS + (a_item, 0))
    blob = code + b'\xff' * (tab - ORG - len(code)) + table + s_item + s_msg + s_xgon
    return blob, lab, tab


def _sub(src, names):
    for k, v in sorted(names.items(), key=lambda kv: -len(kv[0])):
        src = src.replace('#' + k, '#%d' % v)
    return src


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    blob, lab, tab = build()
    assert ORG + len(blob) <= LIMIT, hex(ORG + len(blob))
    assert all(b == 0xff for b in rd(ORG, LIMIT - ORG))
    for p in TAB_POOLS:
        assert rd(p, 4) == RAM_TAB.to_bytes(4, 'big'), hex(p)
    assert rd(SEL_POOL, 4) == SELFN.to_bytes(4, 'big')
    assert rd(0x29d508, 20) == b''.join(a.to_bytes(4, 'big') for a in OLD_STRS) + b'\0' * 4
    return [(ORG - BASE, blob)] + [(p - BASE, tab.to_bytes(4, 'big')) for p in TAB_POOLS] + [(SEL_POOL - BASE, lab['sel'].to_bytes(4, 'big'))]


if __name__ == '__main__':
    print('\n'.join(f'progpatch {o:x} ' + ' '.join(f'{b:02x}' for b in d) for o, d in image_patches()))
