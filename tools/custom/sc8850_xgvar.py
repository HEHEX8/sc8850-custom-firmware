#!/usr/bin/env python3
"""XG の Variation を MU1000 に合わせる (第 112 回)。まず Delay 系 (DELAY L,C,R / DELAY L,R / ECHO / CROSS DELAY)。

純正 + 橋渡し (sc8850_xgbridge.py): Delay 系の Variation はシステムの Delay (40 01 5x) に写すが、種類を選んでも GS の Delay の値は既定のまま
(中央 340 ms、左右なし) で、4 種類とも同じこだま。Return は Delay Level (40 01 58) にそのまま。
MU1000 で測った既定 (local/analysis/xg_calib/var_capture.py、2026-10-22):
  DELAY L,C,R  左 330 ms・右 170 ms・中央 500 ms (左右両方)、500 ms ごとの繰り返し (1 回 −16 dB)
  DELAY L,R    左 250 ms・右 370 ms         ECHO  左 170 ms・右 180 ms、繰り返し −12 dB
  CROSS DELAY  左 170 → 右 340 → 左 520 → 右 690 (1 回 −3.7 dB)
  8850 は 4〜5 dB 大きかった (1 回目のこだま)
直すこと: 種類を選んだとき (橋渡しの DLY_HOOK) に、種類ごとの Pre-LPF / 中央の時間 / 左右の比 / 中央・左・右の大きさ / Feedback を GS の DT1 で出し、
  Return を受けたとき (DLY_LEVEL) は Delay Level = Return x 種類の倍率 / 64。XG On のあとは DELAY L,C,R (MU1000 の XG On の既定)。
GS の Delay の時間の目盛り (40 01 52): 0x01〜0x73 = 0.1〜1000 ms の区間ごとの刻み (8850 で 100 / 200 / 400 / 1000 ms を確かめた)。
左右の比 (53 / 54): 値 x 500 / 120 %。

    local/venv/bin/python tools/custom/sc8850_xgvar.py      (progpatch の行)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_xgbridge as XB  # noqa: E402

BASE = 0x200000
ORG, LIMIT = 0x2dfe00, 0x2e0000          # 空きフラッシュ (Chorus の改造の表の後ろ、0x2e0000 = 本体の設定の保存場所の手前)
DLY_FIRST = 6                            # 橋渡しの XGFX の並びで DELAY L,C,R の番号


def center_ms():
    """GS の Delay Time Center の値 (1〜115) → ms"""
    segs = [(0x01, 0.1, 0.1), (0x14, 2.0, 0.2), (0x23, 5.0, 0.5), (0x2d, 10.0, 1.0), (0x37, 20.0, 2.0), (0x46, 50.0, 5.0), (0x50, 100.0, 10.0),
            (0x5a, 200.0, 20.0), (0x69, 500.0, 50.0)]
    out = {}
    for k, (v0, ms0, st) in enumerate(segs):
        v1 = segs[k + 1][0] if k + 1 < len(segs) else 0x74
        for v in range(v0, v1):
            out[v] = ms0 + (v - v0) * st
    return out


def gs_center(ms):
    t = center_ms()
    return min(t, key=lambda v: abs(t[v] - ms))


def gs_ratio(pct):
    return max(1, min(120, round(pct * 120 / 500)))


# (中央 ms, 左の時間 ms, 右の時間 ms, 中央・左・右の大きさ, Feedback (64 = 0), 倍率 (Delay Level = Return x 倍率 / 64))
PRESETS = [
    (500, 333, 167, 89, 127, 118, 74, 38),     # DELAY L,C,R: 1 回目のこだま 左 −1.2 / 右 −1.9 / 中央 −4.3 dB (8850 の既定は +3.2 dB)
    (380, 250, 380, 0, 127, 101, 70, 43),      # DELAY L,R:   左 −0.2 / 右 −2.2 dB、繰り返し −20 dB
    (180, 170, 180, 0, 127, 113, 80, 53),      # ECHO:        左 −0.2 / 右 −1.1 dB、繰り返し −12 dB (0116 の実機で 1.8 dB 小さかったので 43 → 53)
    (340, 170, 340, 0, 127, 91, 106, 34),      # CROSS DELAY: 左 −2.2 / 右 −5.1 dB、1 回 −3.7 dB (GS は左右に交互にできないので、中央の繰り返しで左右の時刻を合わせる)
]


def table():
    out = b''
    for c, l, r, lc, ll, lr, fb, sc in PRESETS:
        cv = gs_center(c)
        cm = center_ms()[cv]
        out += bytes([0, cv, gs_ratio(100 * l / cm), gs_ratio(100 * r / cm), lc, ll, lr, fb, sc, 0, 0, 0, 0, 0, 0, 0])
    return out


SRC = '''
; ===== XG On のあと: DELAY L,C,R にして値を入れる (r11 は使わない: STATE を自分で) =====
xgon:       sts.l   pr,@-r15
            mov.l   r11,@-r15
            mov.l   #STATE,r11
            mov     #DLY_FIRST,r0
            mov.b   r0,@r11                 ; Variation の種類 = DELAY L,C,R
            mov     #1,r0
            mov.b   r0,@(8,r11)             ; Delay 系
            bsr     apply
            nop
            mov.l   @r15+,r11
            lds.l   @r15+,pr
            rts
            nop
; ===== apply (橋渡しの DLY_HOOK): r11 = STATE、@r11 = 種類の番号。Delay 系の 4 種類なら値を出す =====
apply:      sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.b   @r11,r0
            extu.b  r0,r0
            add     #NEG_FIRST,r0
            mov     #4,r1
            cmp/hs  r1,r0
            bt      ap_ret
            shll2   r0
            shll2   r0
            mov.l   #TAB,r8
            add     r0,r8                   ; r8 = 項目 (16 B)
            mov.b   @r8,r0
            bsr     post
            mov     #0x51,r6                ; Pre-LPF
            mov.b   @(1,r8),r0
            bsr     post
            mov     #0x52,r6                ; 中央の時間
            mov.b   @(2,r8),r0
            bsr     post
            mov     #0x53,r6                ; 左の比
            mov.b   @(3,r8),r0
            bsr     post
            mov     #0x54,r6                ; 右の比
            mov.b   @(4,r8),r0
            bsr     post
            mov     #0x55,r6                ; 中央の大きさ
            mov.b   @(5,r8),r0
            bsr     post
            mov     #0x56,r6                ; 左の大きさ
            mov.b   @(6,r8),r0
            bsr     post
            mov     #0x57,r6                ; 右の大きさ
            mov.b   @(7,r8),r0
            bsr     post
            mov     #0x59,r6                ; Feedback
            bsr     level
            nop
ap_ret:     mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
; ===== level (橋渡しの DLY_LEVEL): Delay Level = Return (+9) x 倍率 / 64 (127 で頭打ち)。Delay 系でなければ Return のまま =====
level:      mov.b   @r11,r0
            extu.b  r0,r0
            add     #NEG_FIRST,r0
            mov     #64,r2
            mov     #4,r1
            cmp/hs  r1,r0
            bt      lv_mul
            shll2   r0
            shll2   r0
            mov.l   #TAB,r1
            add     #8,r0
            mov.b   @(r0,r1),r2
            extu.b  r2,r2
lv_mul:     mov.b   @(9,r11),r0
            extu.b  r0,r0
            mulu.w  r0,r2
            sts     macl,r0
            shlr2   r0
            shlr2   r0
            shlr2   r0
            mov     #127,r1
            cmp/hi  r1,r0
            bf      lv_ok
            mov     r1,r0
lv_ok:      mov     #0x58,r6
; ===== post: r0 = 値、r6 = GS の 40 01 の下位 =====
post:       extu.b  r0,r7
            mov     #0x40,r4
            mov.l   #DT1,r3
            jmp     @r3
            mov     #1,r5
; ===== efx (橋渡しの EFX_HOOK): r11 = STATE、@r11 = 種類の番号。表 EFX_TAB (番号, 個数, (EFX のパラメーター, 値) x 個数、0xff で終わり) =====
efx:        sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   #EFX_TAB,r8
            mov.b   @r11,r0
            extu.b  r0,r1
ef_find:    mov.b   @r8,r0
            cmp/eq  #-1,r0
            bt      ef_ret
            extu.b  r0,r0
            cmp/eq  r1,r0
            bt      ef_hit
            mov.b   @(1,r8),r0
            extu.b  r0,r0
            add     r0,r0
            add     #2,r0
            bra     ef_find
            add     r0,r8
ef_hit:     mov.b   @(1,r8),r0
            extu.b  r0,r9                   ; r9 = 個数
            add     #2,r8
ef_loop:    mov.b   @r8,r0
            extu.b  r0,r6
            add     #2,r6                   ; EFX のパラメーター p → 40 03 (02 + p)
            mov.b   @(1,r8),r0
            extu.b  r0,r7
            mov     #0x40,r4
            mov.l   #DT1,r3
            jsr     @r3
            mov     #3,r5
            dt      r9
            bf/s    ef_loop
            add     #2,r8
ef_ret:     mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
'''


# ===== 曲が送る Variation の P を表で EFX の値に (橋渡しの VPARAM_HOOK、第 112 回) =====
# 橋渡しは P の値をそのまま EFX のパラメーターへ写していた (XG の LFO 6 = 0.25 Hz が EFX の Rate の 6 段目 = 0.35 Hz、Pre Delay も単位が違う)。
# EFX の目盛りは資料 (local/definitions/sc8850_efx_domino.json の choices、Rate 0.05〜10 Hz・Pre Delay 0〜100 ms) で、8850 の Tremolo の測定と合った
# (Rate 92 → 4.66 Hz、表は 4.65)。XG の側は資料の table#1 (LFO) と table#2 (Delay Offset、MU1000 の最短の遅れは 6.7 ms + table#2)
ORG2, LIMIT2 = 0x2d9800, 0x2da000        # 空きフラッシュ (XG の追加の改造 0x2d9000〜0x2d9418 の後ろ、bugfix2 0x2da000 の手前)
LUT_RATE, LUT_PDLY, LUT_HALF = 0, 1, 2
# (MSB, LSB): [(P の番号, EFX のパラメーター, 表)]  (EFX のパラメーターは橋渡しの写し方と同じ所)
VP_MAP = {(0x41, 0x00): [(1, 4, LUT_RATE), (4, 3, LUT_PDLY)], (0x42, 0x00): [(1, 4, LUT_RATE), (4, 3, LUT_PDLY)],
          (0x57, 0x00): [(1, 4, LUT_RATE), (4, 3, LUT_PDLY)], (0x43, 0x00): [(1, 4, LUT_RATE), (4, 3, LUT_PDLY)],
          (0x44, 0x00): [(1, 2, LUT_RATE), (3, 1, LUT_PDLY)], (0x48, 0x00): [(1, 2, LUT_RATE)],
          (0x46, 0x00): [(1, 2, LUT_RATE), (2, 3, LUT_HALF)], (0x47, 0x00): [(1, 2, LUT_RATE), (2, 3, LUT_HALF)],
          (0x4e, 0x00): [(1, 5, LUT_RATE)]}
# XG の既定 (P1, P2, P3, P4)。CHORUS1 / CHORUS2 / CELESTE1 / CELESTE2 は MU1000 の測定と合った (local/analysis/xg_calib/cho_fit.py の XG_DEF)
XG_DEF = {(0x41, 0x00): (6, 54, 77, 106), (0x42, 0x00): (12, 32, 64, 0), (0x43, 0x00): (14, 14, 104, 2), (0x44, 0x00): (12, 25, 16, 0),
          (0x48, 0x00): (8, 111, 74, 104)}


def efx_choices(efx, name):
    import json
    d = json.load(open(os.path.join(paths.ROOT, 'local', 'definitions', 'sc8850_efx_domino.json')))
    pg = [p for p in d['pages'] if p.get('type') == efx][0]
    return [p for p in pg['params'] if p['name'] == name][0]['choices']


def luts():
    import json
    xt = json.load(open(os.path.join(paths.ROOT, 'local', 'definitions', 'xg_effect_tables.json')))
    hz = [float(c) for c in efx_choices('0142', 'Rate')]
    ms = [float(c.replace('ms', '')) for c in efx_choices('0142', 'Pre Dly')]
    near = lambda tab, x: min(range(len(tab)), key=lambda i: abs(tab[i] - x))
    rate = bytes(near(hz, xt['lfo_hz'][v]) for v in range(128))
    pdly = bytes(near(ms, 6.7 + xt['delay_offset_ms'][v]) for v in range(128))
    half = bytes(v // 2 for v in range(128))
    return [rate, pdly, half]


def vp_table():
    idx = {(m, l): i for i, (m, l, t, p) in enumerate(XB.XGFX)}
    return b''.join(bytes([idx[k], pn, ep, lt]) for k, es in VP_MAP.items() for pn, ep, lt in es) + b'\xff'


def def_presets():
    """XG の既定 (XG_DEF) を同じ表に通した、種類を選んだときの EFX の値"""
    L = luts()
    out = {}
    for k, (p1, p2, p3, p4) in XG_DEF.items():
        vals = {1: p1, 2: p2, 3: p3, 4: p4}
        out[k] = [(ep, L[lt][vals[pn]]) for pn, ep, lt in VP_MAP[k] if lt != LUT_HALF]
    return out


SRC2 = '''
; ===== vparam (橋渡しの VPARAM_HOOK): r4 = 種類の番号、r5 = P の番号、r6 = 値。表 VP_TAB (番号, P, EFX のパラメーター, 表) にあれば換算して出す =====
vparam:     mov.l   #VP_TAB,r1
vp_find:    mov.b   @r1,r0
            cmp/eq  #-1,r0
            bt      vp_no
            extu.b  r0,r0
            cmp/eq  r4,r0
            bf      vp_next
            mov.b   @(1,r1),r0
            extu.b  r0,r0
            cmp/eq  r5,r0
            bt      vp_hit
vp_next:    bra     vp_find
            add     #4,r1
vp_no:      rts
            mov     #0,r0
vp_hit:     sts.l   pr,@-r15
            mov.b   @(3,r1),r0
            extu.b  r0,r0
            shll8   r0
            shlr    r0                      ; 表の番号 x 128
            mov.l   #LUTS,r2
            add     r0,r2
            mov     r6,r0
            and     #0x7f,r0
            mov.b   @(r0,r2),r7
            extu.b  r7,r7
            mov.b   @(2,r1),r0
            extu.b  r0,r6
            add     #2,r6                   ; EFX のパラメーター p → 40 03 (02 + p)
            mov     #0x40,r4
            mov.l   #DT1,r3
            jsr     @r3
            mov     #3,r5
            lds.l   @r15+,pr
            rts
            mov     #1,r0
            .pool
'''


def build2():
    _, labels = XB.build()
    luts_at = ORG2 + 0x100
    tab_at = luts_at + 3 * 128
    code, lab = SA.assemble(ORG2, _sub(SRC2, dict(VP_TAB=tab_at, LUTS=luts_at, DT1=labels['dt1_1'])))
    assert ORG2 + len(code) <= luts_at
    data = b''.join(luts()) + vp_table()
    assert luts_at + len(data) <= LIMIT2
    return code, lab, luts_at, data


# ===== XG モードの CC71 (Harmonic Content) / CC74 (Brightness) を換算してから効かせる (第 112 回、おジャ魔女の 2 曲) =====
# 純正は CC の表 0x200568 (CC71) / 0x200574 (CC74) の処理 0x207e68 / 0x207edc が値をそのままパートの +0x3af / +0x3ae (GS の TVF の欄) へ書く。
# 2 台で測った効き方 (local/analysis/xg_calib/cc_curve.py、Saw Lead、64 のときとの高い倍音の差): CC74 = 32 で MU1000 −17 / 8850 −27 dB (閉じすぎ)、
# 80 で +2.3 / +1.1 (開きが足りない)、CC71 = 96 で +5.6 / +12.1 (Resonance が強すぎ)。曲は CC74 を 30〜60、CC71 を 70〜110 でよく使う
ORG3 = 0x2d9b00
L72_AT = 0x2d9da0                        # CC72 の表 (xform 7 の本体の後ろ)
CC_POOLS = {71: (0x200568, 0x207e68), 72: (0x20056c, 0x207e86), 74: (0x200574, 0x207edc)}
# CC72 (Release Time、0128 の次の版から): MU1000 は 64〜88 で余韻がほとんど変わらず 96 から急に伸びる (Strings 64〜88 で 0.21 秒、96 で 0.41、112 で 1.50)。
# 8850 は 64 を超えるとすぐ伸びる (88 で 1.21、96 で 1.78)。64 より上を 2 台の余韻の時間が合う折れ線で縮める (local/analysis/xg_calib/cc_env.py release)
CC72_POINTS = [(0, 0), (64, 64), (88, 68), (96, 76), (112, 100), (127, 127)]


def cc72_lut():
    import numpy as np
    x, y = zip(*CC72_POINTS)
    return bytes(int(round(float(np.interp(v, x, y)))) for v in range(128))


def cc_luts():
    # 64 より下: 0125 は 0.6 倍だったが、9:50〜11:15 の MU1000 の測定は SD-90 の Center Canceler がかかっていた。測り直した値で
    # Saw Lead は純正の受け方が MU1000 に近く (32 で −23 / −27 dB)、Piano は閉じすぎ (−17 / −25) → 間をとって 0.85 倍
    l74 = bytes(min(127, 64 + (v - 64) * 2) if v >= 64 else round(64 - (64 - v) * 0.85) for v in range(128))
    l71 = bytes(round(64 + (v - 64) * 0.5) for v in range(128))
    return l71, l74


SRC3 = '''
; ===== CC71 / CC74 (CC の表から): r4 = 値、r5 = チャンネルのパートの並び。XG モードのときだけ値を表で直して純正の処理へ =====
cc71:       mov.l   #XGFLAG,r1
            mov.w   @r1,r0
            tst     r0,r0
            bt      c71_go
            mov.l   #L71,r1
            extu.b  r4,r0
            mov.b   @(r0,r1),r4
            extu.b  r4,r4
c71_go:     mov.l   #OLD71,r0
            jmp     @r0
            nop
cc74:       mov.l   #XGFLAG,r1
            mov.w   @r1,r0
            tst     r0,r0
            bt      c74_go
            mov.l   #L74,r1
            extu.b  r4,r0
            mov.b   @(r0,r1),r4
            extu.b  r4,r4
c74_go:     mov.l   #OLD74,r0
            jmp     @r0
            nop
cc72:       mov.l   #XGFLAG,r1
            mov.w   @r1,r0
            tst     r0,r0
            bt      c72_go
            mov.l   #L72,r1
            extu.b  r4,r0
            mov.b   @(r0,r1),r4
            extu.b  r4,r4
c72_go:     mov.l   #OLD72,r0
            jmp     @r0
            nop
            .pool
'''


# ===== xform 7: XG の遅れ (0.1 ms、2 バイトの値) → GS の Delay Time Center の値 (1〜115、center_ms() の目盛りで、その ms 以上のいちばん近い段) =====
SRC4 = '''
center:     mov.l   #CTAB,r1                ; r4 = 0.1 ms の値。CTAB = 段ごとの上限 (0.1 ms、u16、段 1〜115)
            mov     #1,r0
ce_loop:    mov.w   @r1+,r2
            extu.w  r2,r2
            cmp/hs  r4,r2
            bt      ce_ret
            mov     #115,r2
            cmp/eq  r2,r0
            bt      ce_ret
            bra     ce_loop
            add     #1,r0
ce_ret:     rts
            nop
            .pool
'''


def center_table():
    """段 v (1〜115) の上限: 次の段との中点 (0.1 ms)"""
    t = center_ms()
    out = b''
    for v in range(1, 116):
        hi = (t[v] + t[v + 1]) / 2 if v + 1 in t else 10000
        out += min(65535, int(round(hi * 10))).to_bytes(2, 'big')
    return out


def build3():
    lut_at = ORG3 + 0x80
    code, lab = SA.assemble(ORG3, _sub(SRC3, dict(XGFLAG=XB.XGFLAG, L71=lut_at, L74=lut_at + 128, L72=L72_AT, OLD71=CC_POOLS[71][1], OLD72=CC_POOLS[72][1],
                                                  OLD74=CC_POOLS[74][1])))
    assert ORG3 + len(code) <= lut_at
    l71, l74 = cc_luts()
    ctab_at = lut_at + 256
    c4, lab4 = SA.assemble(ctab_at + 232, _sub(SRC4, dict(CTAB=ctab_at)))
    lab.update(lab4)
    data = l71 + l74 + center_table() + b'\xff\xff' + c4
    assert lut_at + len(data) <= L72_AT, hex(lut_at + len(data))
    data += b'\xff' * (L72_AT - lut_at - len(data)) + cc72_lut()
    assert lut_at + len(data) <= LIMIT2 and len(center_table()) == 230
    return code, lab, lut_at, data


def _sub(src, names):
    for k, v in sorted(names.items(), key=lambda kv: -len(kv[0])):
        src = src.replace('#' + k, '#%d' % v)
    return src


def build():
    _, labels = XB.build()
    tab_at = ORG + 0x120
    efx_at = tab_at + 0x40
    code, lab = SA.assemble(ORG, _sub(SRC, dict(STATE=XB.STATE, DLY_FIRST=DLY_FIRST, NEG_FIRST=-DLY_FIRST, TAB=tab_at, EFX_TAB=efx_at,
                                                DT1=labels['dt1_1'])))
    assert ORG + len(code) <= tab_at, hex(ORG + len(code))
    t = table()
    assert len(t) <= 0x40
    t = t + b'\xff' * (0x40 - len(t)) + efx_table()
    assert tab_at + len(t) <= LIMIT, hex(tab_at + len(t))
    return code, lab, tab_at, t


# 歪み系の Drive の倍率 (/128、橋渡しの DRV_SCALE): 2 台で Drive を動かして高い倍音 (2 kHz より上の割合) の増え方を比べた (var_drive.py)。
# MU1000 は Drive 127 でも DISTORTION +4.0 / OVERDRIVE +1.8 / AMP SIM +8.0 dB、8850 は Drive 2〜3 で DISTORTION +3.6〜6.2、Drive 11〜16 で AMP SIM 相当。
# OVERDRIVE は 8850 では +2.6 dB より暗くできないので弱めに寄せるだけ
DRV_SCALE = {(0x49, 0x00): 3, (0x4a, 0x00): 4, (0x4b, 0x00): 24}


# 種類を選んだときに EFX へ入れる値: {(MSB, LSB): [(EFX のパラメーター, 値)]}
# Reverb 系 (EFX 01 55、橋渡しは 4 種類とも同じ型): 8850 の Time → RT60 (var_p1.py sc、Time 0〜127 で 1.07〜2.97 秒) から、
#   MU1000 の既定の RT60 (HALL1 1.63 / ROOM1 0.48 / STAGE1 1.79 / PLATE 2.06 秒) になる Time。ROOM1 は届く中でいちばん短い 0
# 歪み系 (EFX 01 10 / 01 11): Level (20) を 127 (MU1000 の SYSTEM つなぎは原音より 9 dB 大きい効果音を足す。8850 は既定 96 / 84 で 7〜12 dB 小さかった)
# Tremolo / Auto Pan (EFX 01 25 / 01 26、Rate = 2、Depth = 3): MU1000 の既定は 4.88 / 3.71 Hz、揺れ 1.4 / 2.0 dB (SYSTEM つなぎで原音が混ざり浅い)、
#   8850 の既定は 3.05 Hz・5.8 dB。8850 の曲線 (var_p1.py --tone) の逆で、Rate 92 / 73、Depth 29 / 45
EFX_PRESETS = {(0x01, 0x00): [(3, 69)], (0x02, 0x00): [(3, 0)], (0x03, 0x00): [(3, 80)], (0x04, 0x00): [(3, 92)],
               (0x49, 0x00): [(20, 127)], (0x4a, 0x00): [(20, 127)], (0x4b, 0x00): [(20, 127)],
               (0x46, 0x00): [(2, 92), (3, 29)], (0x47, 0x00): [(2, 73), (3, 45)],
               # REVERSE GATE (EFX 01 56): 8850 で普通の Gate になっていた → Type 1 (Reverse)
               (0x0c, 0x00): [(1, 1)],
               # ROTARY SP (EFX 01 22、Hi Gain 18): 8850 は高い倍音が 14 dB 多かった → −12 dB (52)
               (0x45, 0x00): [(18, 52)], (0x56, 0x00): [(18, 52)],
               # AUTO WAH / TOUCH WAH (EFX 01 21、Fil Type 1、Peak 4): 8850 は BPF で細く明るかった (高い倍音 +15 dB、持続音 −9 dB) → LPF、Peak 30
               (0x4e, 0x00): [(1, 0), (4, 30)], (0x52, 0x00): [(1, 0), (4, 30)]}


def efx_table():
    idx = {(m, l): i for i, (m, l, t, p) in enumerate(XB.XGFX)}
    out = b''
    presets = dict(EFX_PRESETS)
    for k, v in def_presets().items():
        presets[k] = presets.get(k, []) + v
    for key, ps in presets.items():
        out += bytes([idx[key], len(ps)]) + b''.join(bytes([p, v]) for p, v in ps)
    return out + b'\xff'


# 量の道 (Mix) の種類の Mix の倍率 (/128、橋渡しの MIX_SCALE)。EFX の Level は原音ごと絞るので使わない (0122 で EARLY REF1 の Level を下げたら
# 持続音まで 2.9 dB 小さくなった)。Gate 系: 8850 は尾が 2〜5 dB 大きかった (MU1000 EARLY REF1 +0.4 / REF2 −0.7 / GATE −2.9、8850 は +2.6 dB)。
# AMBIENCE: MU1000 は真ん中の音にほとんど何もしない (尾 −47 dB)、8850 は −7 dB の残響を足していた
# 0123 で Gate 系の Mix を下げたら、尾は合ったが持続音も 3 dB 下がった (MU1000 は原音に並べて足すので持続音 +6 dB・尾は控えめ。8850 は 1 つのつまみで
# 両方が動く)。持続音を優先して Gate 系は 128 のまま、AMBIENCE だけ半分に (持続音は元から近い)
MIX_SCALE = {(0x58, 0x00): 64}


def enable():
    """橋渡しの呼び口をこの改造に向ける (sc8850_mods.py が XB.image_patches の前に、xgcho.enable のあとで呼ぶ)。
    XG On のあとは Chorus の改造の xgon_post から続けて呼ばれる (XC.XGON_NEXT)"""
    _, lab, _, _ = build()
    XB.DLY_HOOK, XB.DLY_LEVEL, XB.EFX_HOOK = lab['apply'], lab['level'], lab['efx']
    XB.VPARAM_HOOK = build2()[1]['vparam']
    XB.CENTER_FN = build3()[1]['center']
    XB.DRV_SCALE = dict(DRV_SCALE)
    XB.MIX_SCALE = dict(MIX_SCALE)
    import sc8850_xgcho as XC
    XC.XGON_NEXT = lab['xgon']


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    rd = lambda a, n: bytes(img[a - BASE:a - BASE + n])
    code, lab, tab_at, t = build()
    assert (XB.DLY_HOOK, XB.DLY_LEVEL, XB.EFX_HOOK) == (lab['apply'], lab['level'], lab['efx'])
    assert all(b == 0xff for b in rd(ORG, LIMIT - ORG))
    c2, lab2, luts_at, data = build2()
    assert XB.VPARAM_HOOK == lab2['vparam']
    assert all(b == 0xff for b in rd(ORG2, LIMIT2 - ORG2))
    assert luts_at + len(data) <= ORG3
    c3, lab3, lut3, d3 = build3()
    out = [(ORG - BASE, code), (tab_at - BASE, t), (ORG2 - BASE, c2), (luts_at - BASE, data), (ORG3 - BASE, c3), (lut3 - BASE, d3)]
    for cc, (pool, old) in CC_POOLS.items():
        assert rd(pool, 4) == old.to_bytes(4, 'big'), (cc, rd(pool, 4).hex())
        out.append((pool - BASE, lab3[f'cc{cc}'].to_bytes(4, 'big')))
    return out


if __name__ == '__main__':
    for c, l, r, *_ in PRESETS:
        cv = gs_center(c)
        print(c, '→', cv, center_ms()[cv], 'ms  比', gs_ratio(100 * l / center_ms()[cv]), gs_ratio(100 * r / center_ms()[cv]))
    print({k: hex(v) for k, v in build()[1].items()})
