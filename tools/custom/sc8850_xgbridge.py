#!/usr/bin/env python3
"""XG -> GS bridge for the hidden XG mode (round 67): XG parameters the firmware ignores are translated into GS DT1
messages and posted to the panel's virtual MIDI input (0x258b50 parser + queue 4 + RTOS flag, as the panel's own
0x28feba does, but without waiting when the queue is full), so the stock GS code applies them. Needs the XG-keep
relay (tools/custom/sc8850_xgkeep.py, which hands panel-buffer Roland messages to the GS processor in XG mode) and
the #31 fix layout of tools/custom/sc8850_bugfix.py (this module re-points the same pool words to its own stepper).

Translated (all approximations, see docs/解析記録.md round 67):
  effects 02 01: Reverb Initial Delay -> Pre-delay (40 01 37), Reverb LPF -> Pre-LPF (32), Chorus LFO Freq / PM Depth /
    Feedback / Delay Offset -> Chorus Rate / Depth / Feedback / Delay (3D / 3E / 3B / 3C), Send Chorus->Reverb (3F);
  Variation (02 01 40-75): delay-family types (05-08) stay on the system Delay (Variation Send -> Delay Send 40 1x 2C,
    time / feedback / level -> 40 01 52 / 59 / 58, return -> 58); other types become the insertion EFX (type table XGFX,
    parameters mapped per type to 40 03 03-16), switched on per part (40 4x 22) by Variation Send > 0 (system
    connection) or for the Variation Part (insertion connection); return -> EFX Level, sends -> EFX To Rev / Cho;
  Insertion Effect 1 (03 00): same type table, EFX on for its Part Number; Insertion 2 ignored;
  Multi EQ (02 40): Gain 1 / 5 -> Low / High Gain, Freq 1 / 5 -> Low / High Freq (40 02 00-03);
  drum setup Variation Send (3n rr 07) -> Delay Send (41 m9 rr).
第 107 回 (2026-10-21) の追加 (送りの量):
  CC94 (XG の Variation Send) も拾う: ファームは XG モードで CC94 を捨てる (0x207d4e が 0x21d622 = XG の旗を見て抜ける)。
    その呼び出しの pool 語 0x207e00 を cc94 に向け、XG のときはチャンネルのパートごとに +0x412 に書き (GS と同じ受信の検査 +0x39e bit 3)、
    SysEx 08 nn 14 と同じ vsend に回す。
  SYSTEM つなぎの量: MU は「原音 + 送り x Return x 効果音」。EFX は挿すしかないので、効きの割合 w = 送り x Return / (127 x 64)
    (送りはいちばん大きいパートのもの) を表 CURVE (F = 127 w / (1 + w)) で引き、種類ごとの量のつまみ (表 AMT) に当てる:
    Balance / Mix のある種類はそれを F に (Return は w に入れたので EFX Level は 127)、Overdrive / Distortion 系 (AMP SIMULATOR ほか) は
    Drive を P1 x F / 64 (P1 を超えない) に、どちらも無い種類 (Tremolo、EQ、Compressor ほか) は F >= 42 (w >= 0.5) のときだけ挿す。
    第 110 回から歪み系は F >= 64 (w >= 1) のときだけ挿す (MU は原音が残るので、それより小さい送りでは原音のままが近い)。
    量のつまみに当たる XG のパラメーターは、SYSTEM つなぎでは直接出さない (Drive は値を覚えて計算し直す)。
  送りを先に送る曲のため、パートごとの送り (SENDS) と挿した印 (ONMAP) を持ち、種類・つなぎ方・Return・送りが変わるたびに
    apply_all が計算し直して、変わったパートにだけ 40 4x 22 を出す。

    local/venv/bin/python tools/custom/sc8850_xgbridge.py > patch.txt
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sh2asm as SA  # noqa: E402
import sc8850_bugfix as BF  # noqa: E402

BASE = 0x200000
ORG = 0x2d8000                          # free program flash (0x2d7000-0x2dffff is 0xff in the stock image and every build)
BUF, STATE = 0x1010800, 0x1010820       # unused RAM (0x1004d34-0x1013740 is never touched by the firmware; 0x1010000 = #32 dummy setup)
# STATE: +0 var type index (0xff none), +1 ins type index, +2 var connection (0 insertion / 1 system), +3 var part (0x7f none),
#        +4 ins part, +5 MSB buffer of 2-byte parameters, +6 EFX owner (0 none / 1 variation / 2 insertion), +7 part the EFX
#        was switched on for (0x7f none), +8 variation is a delay-family type (system Delay),
#        +9 Variation Return (64)、+10 量が Drive の種類の XG の値 (0xff = 未設定)、+11 最後に出した量 (0xff = 出し直す)、
#        +16 Reverb の種類の倍率、+17 Reverb Return の生の値 (tools/custom/sc8850_xgrev.py、XG On で 64)
SENDS, ONMAP = 0x1010840, 0x1010880     # XG パート 0-63 の Variation Send と、送りで EFX を挿した印 (第 107 回)
XGFLAG = 0x1052ca0                      # XG モードの旗 (0x21d622 が読む)
CC94_POOL, CC94_OLD = 0x207e00, 0x21d622   # CC94 の処理 0x207d4e が XG の旗を読む関数の pool 語
AMT_NONE, AMT_MIX, AMT_DRIVE = 0, 1, 2
# GS の EFX の種類 → (量のやり方, パラメーター番号)
AMT_BY_EFX = {0x0155: (AMT_MIX, 16), 0x0156: (AMT_MIX, 16), 0x0142: (AMT_MIX, 16), 0x0123: (AMT_MIX, 16), 0x0140: (AMT_MIX, 16),
              0x0160: (AMT_MIX, 16), 0x0172: (AMT_MIX, 16), 0x0120: (AMT_MIX, 5), 0x0102: (AMT_MIX, 2),
              0x0110: (AMT_DRIVE, 1), 0x0111: (AMT_DRIVE, 1), 0x0202: (AMT_DRIVE, 1), 0x0205: (AMT_DRIVE, 1)}
NONE_MIN = 42                           # 量のつまみの無い種類は F がこれ以上 (w >= 0.5) のときだけ挿す
DRIVE_MIN = 64                          # 歪み系は F がこれ以上 (w >= 1: 効果音が原音と同じ大きさ以上) のときだけ挿す (第 110 回)。
                                        # MU は原音を残して効果音を足すので、送り 60 (w 約 0.5) でも原音がほぼそのまま聞こえる
                                        # (千本桜の ch6-9 を MU1000 で録って確かめた)。8850 の EFX は原音を置き換えるので、
                                        # Drive を下げても挿すと MU から離れる (local/analysis/xg_senbon/README.md)
PARSE, QPOST, SETFLAG, FLAGOBJ, FLAGBIT, DEVID, PARTTAB = 0x258b50, 0x25a846, 0x2942, 0xfffff154, 0x4000, 0x204e30, 0x201a10
XG_HI, XG_CAA, XG_CAE, XG_CB8, GS_RESET = 0x1052ca8, 0x1052caa, 0x1052cae, 0x1052cb8, 0x207f88
PART_SKIP_AT, PART_SKIP_LEN, PART_EPILOGUE = 0x21dd1a, 20, 0x21dd2e
PART_SKIP_OLD = bytes.fromhex('4c18 63e1 6bbc 7301 0009 2e31 7b01 2cbb 27c1 d022'.replace(' ', ''))   # after the #31 shll8 fix
DRUM07_AT, DRUM07_OLD, DRUM07_NEXT = 0x21ef5a, bytes.fromhex('d41a d020 6341 7301 000b 2431'.replace(' ', '')), 0x21ef66
XGON_RESET_POOLS = (0x21e018, 0x20d4a0)  # XG System On's call of the GS reset: in XG mode (0x21df56) and from GS mode (0x20d3b4)
FX_UNMATCHED_POOL, FX_UNMATCHED_AT = 0x21d860, 0x21d848   # the 02 handler's "ignore the rest" for unlisted addresses (pool word, code)
PART_IGNORE_AT, PART_IGNORE_POOL = 0x21dd14, 0x21ddb4   # the part handler's "ignore the rest" for lo 69-7F and parts 64 and up: translate instead (direct entry like 0x21dd1a)
# XG extras (tools/custom/sc8850_xgextra.py): per-part / per-drum-key tables of the parameters without a GS counterpart, valid
# when the magic word is set (XG On / GS reset put the tables to neutral and set it); the part ones are stored by x_part below
XTRA_PART, XTRA_DRUM, MAGIC_AT, MAGIC = 0x1010900, 0x1010c00, 0x10108f8, 0x58473033

# transforms (3 bits): 0 copy (clamp 127), 1 bool (> 0), 2 EQ low freq (>= 0x17 -> 400 Hz), 3 EQ high freq (>= 0x2f -> 6 kHz),
# 4 LPF cutoff -> Pre-LPF 0-7, 5 x2 (clamp 127), 6 0.1 ms units -> EFX delay index (v / 32, clamp 125), 7 0.1 ms -> GS Delay Time Center (v / 128 + 1)
COPY, BOOL, EQLO, EQHI, LPF, X2, MS_EFX, MS_CENTER = range(8)
# 16〜19: Chorus の P1〜P4 を表で GS の Rate / Depth / Feedback / Delay に (tools/custom/sc8850_xgcho.py が CHO_CALIB を立てたときだけ。
# 表は CHO_LUT + (k x 4 + 系統) x 128 + 値、系統 (0 Chorus / 1 Celeste / 2 Flanger / 3 その他) は種類を選んだときに CHO_FAM へ、2026-10-22 第 112 回)
LUT_RATE, LUT_DEPTH, LUT_FB, LUT_DELAY = 16, 17, 18, 19
CHO_CALIB = False
CHO_LUT, CHO_RAM, CHO_NFAM = 0x2df600, 0x1010838, 4   # CHO_RAM: +0 大きさの倍率、+1 Return の生の値、+2 系統
CHO_FAM = CHO_RAM + 2
XGON_POST = None                         # XG On の GS リセットのあとに呼ぶもの (sc8850_xgcho.py)。None は何もしない
DLY_HOOK = None                          # Variation を Delay 系にしたときに呼ぶもの (sc8850_xgvar.py、r11 = STATE)。None は何もしない
DLY_LEVEL = None                         # Delay 系の Return を受けたときに呼ぶもの (r11 = STATE、Return は +9)。None は Return をそのまま 40 01 58 へ
EFX_HOOK = None                          # Variation を EFX の種類にしたときに呼ぶもの (sc8850_xgvar.py、r11 = STATE、@r11 = 種類の番号)。None は何もしない
CENTER_FN = None                         # xform 7 (0.1 ms → GS の Delay Time Center) の本体 (sc8850_xgvar.py)。None は v / 256 + 1 の近似 (第 112 回: 131 ms が 0.6 ms になっていた)
VPARAM_HOOK = None                       # Variation の P を EFX へ出す前に呼ぶもの (sc8850_xgvar.py、r4 = 種類の番号、r5 = P の番号、r6 = 値)。
                                         # r0 = 1 なら出し終えた (橋渡しは何もしない)、0 ならいつもの写し方。r5 / r6 は保つ。None は何もしない
# 1-byte parameters: (xg hi, xg mid, xg lo, gs hi, gs mid, gs lo, xform); mid 0xff = any part (GS part address substituted)
TABLE1 = [
    (0x02, 0x01, 0x04, 0x40, 0x01, 0x37, X2),      # Reverb Initial Delay -> Pre-delay
    (0x02, 0x01, 0x06, 0x40, 0x01, 0x32, LPF),     # Reverb LPF Cutoff -> Pre-LPF
    (0x02, 0x01, 0x22, 0x40, 0x01, 0x3d, COPY),    # Chorus LFO Freq -> Rate
    (0x02, 0x01, 0x23, 0x40, 0x01, 0x3e, COPY),    # Chorus LFO PM Depth -> Depth
    (0x02, 0x01, 0x24, 0x40, 0x01, 0x3b, COPY),    # Chorus Feedback
    (0x02, 0x01, 0x25, 0x40, 0x01, 0x3c, COPY),    # Chorus Delay Offset -> Delay
    (0x02, 0x01, 0x2e, 0x40, 0x01, 0x3f, COPY),    # Send Chorus To Reverb
    (0x02, 0x40, 0x01, 0x40, 0x02, 0x01, COPY),    # EQ Gain 1 -> Low Gain
    (0x02, 0x40, 0x02, 0x40, 0x02, 0x00, EQLO),    # EQ Freq 1 -> Low Freq
    (0x02, 0x40, 0x11, 0x40, 0x02, 0x03, COPY),    # EQ Gain 5 -> High Gain
    (0x02, 0x40, 0x12, 0x40, 0x02, 0x02, EQHI),    # EQ Freq 5 -> High Freq
]
# XG effect types -> EFX type and parameter map P1..P16 -> EFX parameter 1-20 (40 03 02+p), or 21-31 -> system Delay 40 01 (0x50+p-21)
SYSDLY = 0xffff                         # delay family: the system Delay instead of the EFX
D_LPF, D_CENTER, D_LEVC, D_LEVEL, D_FB = 22, 23, 26, 29, 30


def pm(**kw):
    """pm(P1=(efx param, xform), P3=...) -> 16 bytes"""
    out = [0] * 16
    for k, v in kw.items():
        p, x = v if isinstance(v, tuple) else (v, COPY)
        out[int(k[1:]) - 1] = (x << 5) | p
    return bytes(out)


REVERB = pm(P1=3, P3=2, P5=4, P10=16)
GATE = pm(P2=3, P4=2, P10=16)
CHORUS = pm(P1=4, P2=5, P4=3, P7=17, P9=18, P10=16)
FLANGER = pm(P1=4, P2=5, P3=6, P4=3, P7=17, P9=18, P10=16)
DELAY = pm(P1=(D_CENTER, MS_CENTER), P5=D_FB, P6=D_LEVC, P7=D_LPF, P10=D_LEVEL)
DIST_DLY = pm(P1=(6, MS_EFX), P4=7, P5=10, P6=1)
XGFX = [
    (0x00, 0x00, 0x0000, pm()),                              # NO EFFECT -> Thru
    (0x40, 0x00, 0x0000, pm()),                              # THRU
    (0x01, 0x00, 0x0155, REVERB), (0x02, 0x00, 0x0155, REVERB), (0x03, 0x00, 0x0155, REVERB), (0x04, 0x00, 0x0155, REVERB),
    (0x05, 0x00, SYSDLY, pm(P3=(D_CENTER, MS_CENTER), P5=D_FB, P6=D_LEVC, P7=D_LPF, P10=D_LEVEL)),   # DELAY L,C,R
    (0x06, 0x00, SYSDLY, DELAY),                             # DELAY L,R
    (0x07, 0x00, SYSDLY, pm(P1=(D_CENTER, MS_CENTER), P2=D_FB, P5=D_LPF, P10=D_LEVEL)),              # ECHO
    (0x08, 0x00, SYSDLY, pm(P1=(D_CENTER, MS_CENTER), P3=D_FB, P5=D_LPF, P10=D_LEVEL)),              # CROSS DELAY
    (0x09, 0x00, 0x0156, GATE), (0x0a, 0x00, 0x0156, GATE), (0x0b, 0x00, 0x0156, GATE), (0x0c, 0x00, 0x0156, GATE),
    (0x14, 0x00, 0x0155, pm(P1=2, P10=16)),                  # KARAOKE
    (0x41, 0x00, 0x0142, CHORUS), (0x42, 0x00, 0x0142, CHORUS), (0x57, 0x00, 0x0142, CHORUS),   # CHORUS, CELESTE, ENSEMBLE DETUNE
    (0x43, 0x00, 0x0123, FLANGER),                           # FLANGER
    (0x44, 0x00, 0x0140, pm(P1=2, P2=3, P3=1, P7=17, P9=18, P10=16)),                              # SYMPHONIC -> Hexa Chorus
    (0x45, 0x00, 0x0122, pm(P1=(11, EQHI), P7=17, P9=18)), (0x56, 0x00, 0x0122, pm(P1=(11, EQHI), P7=17, P9=18)),   # ROTARY SP
    (0x46, 0x00, 0x0125, pm(P1=2, P2=3, P7=17, P9=18)),      # TREMOLO
    (0x47, 0x00, 0x0126, pm(P1=2, P2=3, P7=17, P9=18)),      # AUTO PAN
    (0x48, 0x00, 0x0120, pm(P1=2, P2=3, P3=1, P4=4, P7=17, P9=18, P10=5)),                         # PHASER
    (0x49, 0x00, 0x0111, pm(P1=1, P3=17, P5=20)),            # DISTORTION
    (0x4a, 0x00, 0x0110, pm(P1=1, P3=17, P5=20)),            # OVERDRIVE
    (0x4b, 0x00, 0x0110, pm(P1=1, P2=2, P4=20)),             # AMP SIMULATOR
    (0x4c, 0x00, 0x0100, pm(P1=2, P2=5, P3=7, P4=6, P5=4, P6=(1, EQLO), P7=(3, EQHI))),           # 3-BAND EQ
    (0x4d, 0x00, 0x0100, pm(P1=(1, EQLO), P2=2, P3=(3, EQHI), P4=4)),                              # 2-BAND EQ
    (0x4e, 0x00, 0x0121, pm(P1=5, P2=6, P3=3, P4=4, P7=17, P9=18)),                                # AUTO WAH
    (0x52, 0x00, 0x0121, pm(P1=2, P2=3, P3=4, P7=17, P9=18)),                                      # TOUCH WAH
    (0x50, 0x00, 0x0160, pm(P1=1, P10=16)),                  # PITCH CHANGE (coarse only)
    (0x51, 0x00, 0x0102, pm(P2=1, P3=2, P7=17, P9=18)),      # AURAL EXCITER -> Enhancer
    (0x53, 0x00, 0x0130, pm(P1=1, P2=2, P5=20)),             # COMPRESSOR
    (0x54, 0x00, 0x0000, pm()), (0x55, 0x00, 0x0000, pm()),  # NOISE GATE, VOICE CANCEL -> Thru
    (0x58, 0x00, 0x0155, pm(P1=2, P10=16)),                  # AMBIENCE
    (0x5b, 0x00, 0x0172, pm(P2=2, P10=16)),                  # LO-FI
    (0x5c, 0x00, 0x0205, DIST_DLY), (0x5e, 0x00, 0x0205, DIST_DLY), (0x60, 0x00, 0x0205, DIST_DLY),   # DIST+DELAY, COMP+DIST+DELAY, WAH+DIST+DELAY
    (0x5d, 0x00, 0x0202, DIST_DLY), (0x5f, 0x00, 0x0202, DIST_DLY), (0x61, 0x00, 0x0202, DIST_DLY),   # OD+DELAY, COMP+OD+DELAY, WAH+OD+DELAY
]
THRU_IDX = 1
XGFX_ENTRY = 20


def curve():
    """CURVE[i]: 送り x Return を 128 で割った i (0-127) → F = 127 w / (1 + w)、w = (128 i + 64) / 8128"""
    out = []
    for i in range(128):
        w = (128 * i + 64) / 8128
        out.append(min(127, round(127 * w / (1 + w))))
    return bytes(out)


# 歪み系の Drive の倍率 (/128): XG の P1 x F / 64 にさらに掛ける。開発版だけ (sc8850_xgvar.py が入れる)。無い種類は 128 (そのまま)
DRV_SCALE = {}


def drv_table():
    return bytes(DRV_SCALE.get((m, l), 128) for m, l, t, p in XGFX)


# 量の道 (Mix) の種類の Mix の倍率 (/128): F にさらに掛ける。開発版だけ (sc8850_xgvar.py が入れる)。無い種類は 128 (そのまま)
MIX_SCALE = {}


def mix_table():
    return bytes(MIX_SCALE.get((m, l), 128) for m, l, t, p in XGFX)


def amt_table():
    return bytes((AMT_BY_EFX.get(t, (AMT_NONE, 0))[0] << 5) | AMT_BY_EFX.get(t, (AMT_NONE, 0))[1] for m, l, t, p in XGFX)


def table1():
    lut = {0x22: LUT_RATE, 0x23: LUT_DEPTH, 0x24: LUT_FB, 0x25: LUT_DELAY}
    return [e[:6] + (lut[e[2]],) if CHO_CALIB and e[:2] == (0x02, 0x01) and e[2] in lut else e for e in TABLE1]


def tables():
    t1 = b''.join(bytes(e) + b'\x00' for e in table1()) + b'\xff' * 8
    fx = b''.join(bytes([m, l, t >> 8, t & 0xff]) + p for m, l, t, p in XGFX) + b'\xff' * 4
    return t1, fx


SRC = '''
; ===== entry points =====
noresume:   mov.l   #XG_CAE,r1
            mov     #-1,r0
            mov.w   r0,@r1
skip:       mov.l   #XG_CAA,r1              ; the XG byte stepper: translate the byte unless it is at the resume address
            mov.w   @r1,r0
            extu.w  r0,r0
            mov.l   #XG_CAE,r3
            mov.w   @r3,r2
            extu.w  r2,r2
            cmp/eq  r2,r0
            bf      step
            mov.l   #XG_CB8,r3
            mov.l   @r3,r3
            tst     r3,r3
            bt      step                    ; no resume handler (never set): just step
            jmp     @r3                     ; the firmware's handler takes this byte
            nop
step:       sts.l   pr,@-r15
            bsr     xlate
            nop
            lds.l   @r15+,pr
            mov.l   #XG_CAA,r1
            mov.w   @r1,r0
            extu.w  r0,r2
            mov     r2,r0
            and     #0x7f,r0
            cmp/eq  #0x7f,r0
            bf      inc1
            add     #0x7f,r2
            add     #1,r2
inc1:       add     #1,r2
            mov.w   r2,@r1
            mov.l   #skip,r0
            rts
            nop
            .pool
part_skip:  mov     r13,r4                  ; replaces 0x21dd1a: direct entry at Dry Level / Variation Send (r13 data, r12 part, r11 addr, r14 &caa, r7 &cae)
            sts.l   pr,@-r15
            bsr     xlate
            nop
            lds.l   @r15+,pr
            mov.w   @r14,r3
            add     #1,r3
            mov.w   r3,@r14
            shll8   r12
            extu.b  r11,r11
            add     #1,r11
            or      r11,r12
            mov.w   r12,@r7
            mov.l   #skip,r0
            mov.l   #PART_EPILOGUE,r1
            jmp     @r1
            nop
            .pool
drum07:     sts.l   pr,@-r15                ; drum setup 3n rr 07 Variation Send -> 41 m9 rr Delay Send
            mov.l   r8,@-r15
            mov     r4,r7
            mov.l   #XG_HI,r1
            mov.b   @r1,r0
            and     #0x0f,r0
            mov     #8,r1
            cmp/hs  r1,r0
            bt      d7skip
            mov     r0,r5
            and     #1,r0
            shll2   r0
            shll2   r0
            add     #9,r0
            mov     r0,r8                   ; gs mid = (n & 1) << 4 | 9
            mov     r5,r0
            shlr    r0
            shll2   r0
            shll2   r0
            add     #0x41,r0
            mov     r0,r4                   ; gs hi = 0x41 + (n >> 1) << 4
            mov     r8,r5
            mov.l   #XG_CAA,r1
            mov.w   @r1,r0
            extu.w  r0,r0
            shlr8   r0
            mov     r0,r6                   ; note
            bsr     dt1_1
            nop
d7skip:     mov.l   #XG_CAA,r1
            mov.w   @r1,r3
            add     #1,r3
            mov.w   r3,@r1
            mov.l   #DRUM07_NEXT,r0
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
xgon_init:  mov.l   #STATE,r1               ; XG System On: reset the bridge state, then the stock GS reset
            mov     #-1,r0
            mov.b   r0,@r1
            mov.b   r0,@(1,r1)
            mov     #1,r0
            mov.b   r0,@(2,r1)
            mov.b   r0,@(8,r1)
            mov     #0x7f,r0
            mov.b   r0,@(3,r1)
            mov.b   r0,@(4,r1)
            mov.b   r0,@(7,r1)
            mov     #0,r0
            mov.b   r0,@(5,r1)
            mov.b   r0,@(6,r1)
            mov     #64,r0
            mov.b   r0,@(9,r1)              ; Variation Return 64
            mov     #-1,r0
            mov.b   r0,@(10,r1)
            mov.b   r0,@(11,r1)
            mov     #64,r0
            add     #16,r1                  ; Reverb の倍率 (+16) と Return (+17) を中立に (tools/custom/sc8850_xgrev.py)
            mov.b   r0,@r1
            mov.b   r0,@(1,r1)
            mov.l   #SENDS,r1               ; 送りと挿した印を 0 に (SENDS と ONMAP は続いている、128 B)
            mov     #0,r2
            mov     #32,r0
xi_clr:     mov.l   r2,@r1
            dt      r0
            bf/s    xi_clr
            add     #4,r1
            mov.l   #CHO_RAM,r1             ; Chorus の倍率・Return 64、系統 0 (tools/custom/sc8850_xgcho.py)
            mov     #64,r0
            mov.b   r0,@r1
            mov.b   r0,@(1,r1)
            mov     #0,r0
            mov.b   r0,@(2,r1)
            sts.l   pr,@-r15
            mov.l   #GS_RESET,r0
            jsr     @r0
            nop
            lds.l   @r15+,pr
            mov.l   #XGON_POST,r0
            jmp     @r0
            nop
xgon_none:  rts
            nop
            .pool
; ===== dt1_1: post F0 41 dev 42 12 r4 r5 r6 r7 sum F7 ; dt1_2: two data bytes (r7 = b0 << 8 | b1) =====
dt1_1:      sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            bra     dt1_c
            mov     #11,r8
dt1_2:      sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov     #12,r8
dt1_c:      mov.l   #BUF,r1
            mov     #-16,r0
            mov.b   r0,@r1
            mov     #0x41,r0
            mov.b   r0,@(1,r1)
            mov     #0x42,r0
            mov.b   r0,@(3,r1)
            mov     #0x12,r0
            mov.b   r0,@(4,r1)
            mov     r4,r0
            mov.b   r0,@(5,r1)
            mov     r5,r0
            mov.b   r0,@(6,r1)
            mov     r6,r0
            mov.b   r0,@(7,r1)
            mov     r4,r3
            add     r5,r3
            add     r6,r3
            mov     r8,r0
            cmp/eq  #12,r0
            bt      two
            mov     r7,r0
            and     #0x7f,r0
            mov.b   r0,@(8,r1)
            add     r0,r3
            bra     sum
            mov     #9,r2
two:        mov     r7,r0
            shlr8   r0
            and     #0x7f,r0
            mov.b   r0,@(8,r1)
            add     r0,r3
            mov     r7,r0
            and     #0x7f,r0
            mov.b   r0,@(9,r1)
            add     r0,r3
            mov     #10,r2
sum:        neg     r3,r0
            and     #0x7f,r0
            mov     r0,r3
            mov     r2,r0
            mov.b   r3,@(r0,r1)
            add     #1,r0
            mov     #-9,r3
            mov.b   r3,@(r0,r1)
            mov.l   #DEVID,r0
            jsr     @r0
            nop
            mov.l   #BUF,r1
            mov.b   r0,@(2,r1)
            add     #-48,r15
            mov     r15,r9
            mov.l   #PARSE,r0
            mov.l   #BUF,r4
            mov     r8,r5
            mov     r9,r6
            jsr     @r0
            mov     #0,r7
            exts.w  r0,r8
dloop:      cmp/pl  r8
            bf      ddone
            mov.l   @r9+,r4
            mov     #4,r5
            mov.l   #QPOST,r0
            jsr     @r0
            nop
            bra     dloop
            add     #-1,r8
ddone:      add     #48,r15
            mov.l   #FLAGOBJ,r4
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
; ===== xform: r4 = value (14-bit), r5 = code -> r0 =====
xform:      mov     r5,r0
            cmp/eq  #1,r0
            bt      xf_bool
            cmp/eq  #2,r0
            bt      xf_eqlo
            cmp/eq  #3,r0
            bt      xf_eqhi
            cmp/eq  #4,r0
            bt      xf_lpf
            cmp/eq  #5,r0
            bt      xf_x2
            cmp/eq  #6,r0
            bt      xf_msefx
            cmp/eq  #7,r0
            bt      xf_center
            mov     #16,r1
            cmp/hs  r1,r0
            bt      xf_lut
xf_copy:    mov     r4,r0
            bra     xf_clamp
            mov     #127,r1
xf_bool:    mov     #0,r0
            cmp/pl  r4
            bf      xf_ret
            rts
            mov     #1,r0
xf_eqlo:    mov     #0x17,r1
            bra     xf_thr
            nop
xf_eqhi:    mov     #0x2f,r1
xf_thr:     mov     #0,r0
            cmp/hs  r1,r4
            bf      xf_ret
            rts
            mov     #1,r0
xf_lpf:     mov     #0x38,r0
            sub     r4,r0
            cmp/pl  r0
            bt      xf_lpf1
            rts
            mov     #0,r0
xf_lpf1:    shlr2   r0
            bra     xf_clamp
            mov     #7,r1
xf_x2:      mov     r4,r0
            shll    r0
            bra     xf_clamp
            mov     #127,r1
xf_msefx:   mov     r4,r0
            shlr2   r0
            shlr2   r0
            shlr    r0
            bra     xf_clamp
            mov     #125,r1
xf_center:  mov.l   #CENTER_FN,r0           ; 0.1 ms → GS の Delay Time Center (sc8850_xgvar.py が目盛りから引く。無ければ下の近似)
            jmp     @r0
            nop
xf_center0: mov     r4,r0
            shlr8   r0
            add     #1,r0
            mov     #0x73,r1
xf_clamp:   cmp/gt  r1,r0
            bf      xf_ret
            mov     r1,r0
xf_ret:     rts
            nop
xf_lut:     add     #-16,r0                 ; 表引き: CHO_LUT + (k x 4 + 系統) x 128 + 値
            mov.l   #CHO_FAM,r1
            mov.b   @r1,r1
            extu.b  r1,r1
            shll2   r0
            add     r1,r0
            shll8   r0
            shlr    r0
            mov.l   #CHO_LUT,r1
            add     r1,r0
            extu.b  r4,r1
            mov.b   @(r0,r1),r0
            rts
            extu.b  r0,r0
            .pool
; ===== part_gs: r4 = XG part nn -> r0 = GS hi (0x40 + port << 4), r1 = GS part nibble =====
part_gs:    mov.l   #PARTTAB,r1
            mov     r4,r0
            and     #0x3f,r0
            mov.b   @(r0,r1),r0
            extu.b  r0,r0
            mov     r0,r2
            and     #0x0f,r0
            mov     r0,r1
            mov     r2,r0
            shlr2   r0
            shlr2   r0
            shll2   r0
            shll2   r0
            rts
            add     #0x40,r0
            .pool
; ===== fx_find: r4 = msb, r5 = lsb -> r0 = XGFX index (exact, else lsb 0 of the msb, else Thru) =====
fx_find:    mov.l   #XGFX_TAB,r1
            mov     #0,r2
            mov     #-1,r6                  ; msb-only match
ff_loop:    mov.b   @r1,r0
            cmp/eq  #-1,r0                  ; 0xff ends the table (mov.b sign-extends: compare before extu.b)
            bt      ff_end
            extu.b  r0,r0
            cmp/eq  r4,r0
            bf      ff_next
            mov.b   @(1,r1),r0
            cmp/eq  r5,r0
            bt      ff_hit
            tst     r0,r0
            bf      ff_next
            mov     r2,r6
ff_next:    add     #XGFX_ENTRY,r1
            bra     ff_loop
            add     #1,r2
ff_hit:     rts
            mov     r2,r0
ff_end:     cmp/pz  r6
            bt      ff_msb
            rts
            mov     #THRU_IDX,r0
ff_msb:     rts
            mov     r6,r0
            .pool
; ===== fx_entry: r4 = index -> r0 = entry address =====
fx_entry:   mov     r4,r0
            shll2   r0
            shll2   r0                      ; x16
            mov     r4,r1
            shll2   r1                      ; x4
            add     r1,r0
            mov.l   #XGFX_TAB,r1
            rts
            add     r1,r0
            .pool
; ===== post_type: r4 = index -> EFX type DT1 (40 03 00, 2 bytes); r0 = 1 if a delay-family (system Delay) type =====
post_type:  sts.l   pr,@-r15
            bsr     fx_entry
            nop
            mov     r0,r2
            mov.b   @(2,r2),r0
            cmp/eq  #-1,r0                  ; efx msb 0xff: delay family
            bt      pt_delay
            extu.b  r0,r1
            mov.b   @(3,r2),r0
            extu.b  r0,r7
            shll8   r1
            or      r1,r7
            mov     #0x40,r4
            mov     #3,r5
            bsr     dt1_2
            mov     #0,r6
            lds.l   @r15+,pr
            rts
            mov     #0,r0
pt_delay:   lds.l   @r15+,pr
            rts
            mov     #1,r0
            .pool
; ===== efx_switch: r4 = XG part, r5 = 0 / 1 -> 40 4x 22 =====
efx_switch: sts.l   pr,@-r15
            mov     r5,r7
            bsr     part_gs
            nop
            mov     r0,r4
            mov     r1,r5
            add     #0x40,r5
            mov     #0x22,r6
            bsr     dt1_1
            nop
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ===== fx_param: r4 = type index, r5 = parameter k (1-16), r6 = value (14-bit) =====
fx_param:   sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov     r6,r8
            mov     r5,r2                   ; k (fx_entry uses r0 / r1)
            bsr     fx_entry
            nop
            add     r2,r0
            mov.b   @(3,r0),r0              ; pmap[k-1] = entry + 4 + (k - 1)
            extu.b  r0,r0
            tst     r0,r0
            bt      fp_ret
            mov     r0,r5
            shlr2   r5
            shlr2   r5
            shlr    r5                      ; xform code
            and     #0x1f,r0
            mov     r0,r7                   ; target p
            mov     r8,r4
            bsr     xform
            nop
            mov     r0,r1                   ; value
            mov     r7,r0
            mov     #21,r2
            cmp/hs  r2,r0
            bt      fp_sysdly
            mov     r0,r6
            add     #2,r6
            mov     r1,r7
            mov     #0x40,r4
            bsr     dt1_1
            mov     #3,r5
            bra     fp_ret
            nop
fp_sysdly:  mov     r0,r6
            add     #0x3b,r6                ; 0x50 + p - 21
            mov     r1,r7
            mov     #0x40,r4
            bsr     dt1_1
            mov     #1,r5
fp_ret:     mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ===== xlate: r4 = data byte at XG address (XG_HI, XG_CAA) =====
xlate:      sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov.l   r11,@-r15
            mov     r4,r10                  ; data
            mov.l   #XG_HI,r1
            mov.b   @r1,r0
            extu.b  r0,r8                   ; hi
            mov.l   #XG_CAA,r1
            mov.w   @r1,r0
            extu.w  r0,r9                   ; mid << 8 | lo
            mov.l   #STATE,r11
            mov     r8,r0
            cmp/eq  #2,r0
            bt.far   x_fx
            cmp/eq  #3,r0
            bt.far   x_ins
            cmp/eq  #8,r0
            bt.far   x_part
x_ret:      mov.l   @r15+,r11
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ---- effects 02 ----
x_fx:       mov     r9,r0
            shlr8   r0
            cmp/eq  #1,r0
            bf.far   x_tab
            mov     r9,r0
            and     #0xff,r0                ; lo
            mov     #0x40,r1
            cmp/hs  r1,r0
            bf.far   x_tab                   ; reverb / chorus 1-byte parameters: the table
            mov     #0x56,r1
            cmp/hs  r1,r0
            bf.far   x_var2                  ; 40-55: type / P1-P10, two bytes each
            cmp/eq  #0x56,r0
            bt.far   x_vret
            cmp/eq  #0x58,r0
            bt.far   x_vsrev
            cmp/eq  #0x59,r0
            bt.far   x_vscho
            cmp/eq  #0x5a,r0
            bt.far   x_vconn
            cmp/eq  #0x5b,r0
            bt.far   x_vpart
            mov     #0x70,r1
            cmp/hs  r1,r0
            bf.far   x_ret
            mov     #0x76,r1
            cmp/hs  r1,r0
            bt.far   x_ret
            add     #-0x70,r0
            add     #11,r0                  ; P11-P16
            mov     r0,r5
            bra     x_vparam
            mov     r10,r6
x_var2:     tst     #1,r0
            bf      x_var2odd
            mov     r10,r0
            bra     x_ret
            mov.b   r0,@(5,r11)             ; MSB buffered
x_var2odd:  add     #-0x40,r0
            shlr    r0
            mov     r0,r5                   ; k (0 = type)
            mov.b   @(5,r11),r0
            extu.b  r0,r6
            shll8   r6
            shlr    r6
            or      r10,r6                  ; value = msb << 7 | lsb
            tst     r5,r5
            bf.far   x_vparam
            mov.b   @(5,r11),r0             ; --- variation type ---
            extu.b  r0,r4
            mov     r10,r5
            bsr     fx_find
            nop
            mov.b   r0,@r11
            bsr     var_apply
            nop
            bra     x_ret
            nop
x_vparam:   mov.b   @r11,r0                 ; --- variation parameter k (r5) value (r6) ---
            extu.b  r0,r4
            cmp/eq  #0xff,r0
            bt.far   x_ret
            mov.b   @(8,r11),r0
            tst     r0,r0
            bf      x_vparam2               ; delay family: always (the system Delay)
            mov.b   @(6,r11),r0
            cmp/eq  #1,r0
            bf.far   x_ret                   ; the EFX belongs to the insertion effect now
x_vparam2:  mov.l   #amt_param,r0           ; SYSTEM つなぎで量のつまみに当たるパラメーターは出さない (Drive は覚えて計算し直す)
            jsr     @r0
            nop
            tst     r0,r0
            bf.far   x_ret
            mov.b   @r11,r0
            extu.b  r0,r4
            mov.l   #VPARAM_HOOK,r0         ; 表で換算して出す種類と P (sc8850_xgvar.py)
            jsr     @r0
            nop
            tst     r0,r0
            bf.far   x_ret
            mov.b   @r11,r0
            extu.b  r0,r4
            bsr     fx_param
            nop
            bra     x_ret
            nop
vp_none:    rts
            mov     #0,r0
            .pool
x_vret:     mov.b   @(8,r11),r0             ; Variation Return -> Delay Level / EFX Level
            tst     r0,r0
            bt      x_vret_fx
            mov     r10,r0
            mov.b   r0,@(9,r11)             ; Return を覚える (Delay 系も)
            mov.l   #DLY_LEVEL,r0
            jsr     @r0
            nop
            bra     x_ret
            nop
dly_lvl0:   mov.b   @(9,r11),r0             ; 既定: Return をそのまま Delay Level へ
            extu.b  r0,r7
            mov     #0x40,r4
            mov     #1,r5
            bra     dt1_1
            mov     #0x58,r6
x_vret_fx:  mov     r10,r0
            mov.b   r0,@(9,r11)             ; Return を覚える
            mov.b   @(6,r11),r0
            cmp/eq  #1,r0
            bf.far   x_ret
            mov.b   @(2,r11),r0
            tst     r0,r0
            bt      x_vret_ins
            mov     #-1,r0                  ; SYSTEM: Return は量に入れる (EFX Level は出さない)
            mov.b   r0,@(11,r11)
            mov.l   #apply_all,r0
            jsr     @r0
            nop
            bra     x_ret
            nop
x_vret_ins: mov     #0x40,r4
            mov     #3,r5
            mov     #0x16,r6
            bsr     dt1_1
            mov     r10,r7
            bra     x_ret
            nop
x_vsrev:    mov.b   @(8,r11),r0             ; Send Variation To Reverb -> Delay To Reverb / EFX To Rev
            tst     r0,r0
            bt      x_vsrev_fx
            mov     #0x40,r4
            mov     #1,r5
            mov     #0x5a,r6
            bsr     dt1_1
            mov     r10,r7
            bra     x_ret
            nop
x_vsrev_fx: mov.b   @(6,r11),r0
            cmp/eq  #1,r0
            bf.far   x_ret
            mov     #0x40,r4
            mov     #3,r5
            mov     #0x17,r6
            bsr     dt1_1
            mov     r10,r7
            bra     x_ret
            nop
x_vscho:    mov.b   @(8,r11),r0             ; Send Variation To Chorus -> EFX To Cho
            tst     r0,r0
            bf.far   x_ret
            mov.b   @(6,r11),r0
            cmp/eq  #1,r0
            bf.far   x_ret
            mov     #0x40,r4
            mov     #3,r5
            mov     #0x18,r6
            bsr     dt1_1
            mov     r10,r7
            bra     x_ret
            nop
x_vconn:    mov     r10,r0                  ; Variation Connection (0 insertion / 1 system)
            mov.b   r0,@(2,r11)
            bsr     var_apply
            nop
            bra     x_ret
            nop
x_vpart:    mov     r10,r0                  ; Variation Part
            mov.b   r0,@(3,r11)
            bsr     var_apply
            nop
            bra     x_ret
            nop
            .pool
; var_apply: (re)apply the variation type to the EFX unless it is a delay-family type; switch the EFX for the part (insertion)
var_apply:  sts.l   pr,@-r15
            mov.b   @r11,r0
            extu.b  r0,r4
            cmp/eq  #0xff,r0
            bt      va_ret
            bsr     post_type               ; delay family -> r0 = 1 (nothing posted)
            nop
            mov.b   r0,@(8,r11)
            mov     r0,r1
            mov     #-1,r0
            mov.b   r0,@(11,r11)            ; 量を出し直す
            tst     r1,r1
            bf      va_delay
            mov     #1,r0
            mov.b   r0,@(6,r11)             ; the EFX is the variation's
            mov.l   #EFX_HOOK,r0            ; 種類ごとの EFX の既定の値 (sc8850_xgvar.py)
            jsr     @r0
            nop
            mov.b   @(2,r11),r0
            tst     r0,r0
            bt      va_ins
            mov     #0x7f,r4                ; system connection: 挿入のパートを外し、送りで挿す
            bsr     switch_to
            nop
            bra     va_all
            nop
va_ins:     mov.l   #apply_all,r0           ; insertion: 送りで挿したパートを外してから Variation Part に
            jsr     @r0
            nop
            mov.b   @(3,r11),r0
            extu.b  r0,r4
            bsr     switch_to
            nop
va_ret:     lds.l   @r15+,pr
            rts
            nop
va_delay:   mov.l   #DLY_HOOK,r0            ; 種類ごとの Delay の値 (sc8850_xgvar.py)
            jsr     @r0
            nop
            mov.b   @(6,r11),r0             ; back to the system Delay: release the EFX part
            cmp/eq  #1,r0
            bf      va_ret
            mov     #0,r0
            mov.b   r0,@(6,r11)
            mov     #0x7f,r4
            bsr     switch_to
            nop
va_all:     mov.l   #apply_all,r0
            jsr     @r0
            nop
            bra     va_ret
            nop
; switch_to: r4 = XG part (0x7f none): EFX off for the part switched on before, on for this one
switch_to:  sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov     r4,r8
            mov.b   @(7,r11),r0
            extu.b  r0,r4
            cmp/eq  #0x7f,r0
            bt      st_on
            cmp/eq  r8,r0
            bt      st_ret
            bsr     efx_switch
            mov     #0,r5
st_on:      mov     r8,r0
            mov.b   r0,@(7,r11)
            cmp/eq  #0x7f,r0
            bt      st_ret
            mov     r8,r4
            bsr     efx_switch
            mov     #1,r5
st_ret:     mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ---- insertion effect 1 (03 00) ----
x_ins:      mov     r9,r0
            shlr8   r0
            tst     r0,r0
            bf.far   x_ret                   ; insertion 2 and up: ignored
            mov     r9,r0
            and     #0xff,r0
            mov     #2,r1
            cmp/hs  r1,r0
            bt      x_ins2
            tst     #1,r0                   ; 00 / 01: type MSB / LSB
            bf      x_instype
            mov     r10,r0
            bra     x_ret
            mov.b   r0,@(5,r11)
x_instype:  mov.b   @(5,r11),r0
            extu.b  r0,r4
            mov     r10,r5
            bsr     fx_find
            nop
            mov.b   r0,@(1,r11)
            mov     r0,r4
            bsr     post_type
            nop
            tst     r0,r0
            bf.far   x_ret                   ; a delay-family type as insertion: nothing to put it on
            mov     #2,r0
            mov.b   r0,@(6,r11)             ; the EFX is the insertion effect's
            mov.l   #apply_all,r0           ; 送りで挿したパートを外す
            jsr     @r0
            nop
            mov.b   @(4,r11),r0
            extu.b  r0,r4
            bsr     switch_to
            nop
            bra     x_ret
            nop
x_ins2:     mov     #0x0c,r1
            cmp/hs  r1,r0
            bt      x_ins3
            add     #-1,r0                  ; 02-0B: P1-P10
            mov     r0,r5
            bra     x_insparam
            mov     r10,r6
x_ins3:     cmp/eq  #0x0c,r0
            bf      x_ins4
            mov     r10,r0                  ; Part Number
            mov.b   r0,@(4,r11)
            mov.b   @(6,r11),r0
            cmp/eq  #2,r0
            bf.far   x_ret
            mov     r10,r4
            bsr     switch_to
            nop
            bra     x_ret
            nop
x_ins4:     mov     #0x20,r1
            cmp/hs  r1,r0
            bf.far   x_ret
            mov     #0x26,r1
            cmp/hs  r1,r0
            bt      x_ins5
            add     #-0x20,r0
            add     #11,r0                  ; 20-25: P11-P16
            mov     r0,r5
            bra     x_insparam
            mov     r10,r6
x_ins5:     mov     #0x30,r1
            cmp/hs  r1,r0
            bf.far   x_ret
            mov     #0x44,r1
            cmp/hs  r1,r0
            bt.far   x_ret
            tst     #1,r0                   ; 30-43: P1-P10 as two bytes
            bf      x_ins5odd
            mov     r10,r0
            bra     x_ret
            mov.b   r0,@(5,r11)
x_ins5odd:  add     #-0x30,r0
            shlr    r0
            add     #1,r0
            mov     r0,r5
            mov.b   @(5,r11),r0
            extu.b  r0,r6
            shll8   r6
            shlr    r6
            or      r10,r6
x_insparam: mov.b   @(6,r11),r0
            cmp/eq  #2,r0
            bf.far   x_ret
            mov.b   @(1,r11),r0
            extu.b  r0,r4
            cmp/eq  #0xff,r0
            bt.far   x_ret
            bsr     fx_param
            nop
            bra     x_ret
            nop
            .pool
; ---- multi part 08 nn ----
x_part:     mov     r9,r0
            shlr8   r0
            mov     #0x40,r1
            cmp/hs  r1,r0
            bt.far  x_ret                   ; parts 64 and up: nothing
            mov     r9,r0
            and     #0xff,r0
            cmp/eq  #0x14,r0
            bt      x_part_vs               ; Variation Send
            mov     #0x69,r1
            cmp/hs  r1,r0
            bf.far  x_ret
            mov     #0x6f,r1
            cmp/hs  r1,r0
            bt.far  x_ret                   ; 69-6C Pitch EG, 6D / 6E Velocity Limit: into the extras table (sc8850_xgextra.py)
            mov.l   #MAGIC_AT,r1
            mov.l   @r1,r1
            mov.l   #MAGIC,r2
            cmp/eq  r2,r1
            bf.far  x_ret
            add     #-0x67,r0               ; 69 -> 2 .. 6C -> 5, 6D -> 0, 6E -> 1
            mov     #6,r1
            cmp/hs  r1,r0
            bf      x_pf
            add     #-6,r0
x_pf:       mov     r0,r2
            mov     r9,r0
            shlr8   r0
            and     #0x3f,r0
            mov.l   #PARTTAB,r1
            mov.b   @(r0,r1),r0             ; internal part index
            extu.b  r0,r0
            shll2   r0
            shll    r0
            mov.l   #XTRA_PART,r1
            add     r0,r1
            add     r2,r1
            mov     r10,r0
            mov.b   r0,@r1
            bra     x_ret
            nop
x_part_vs:  mov     r9,r4
            shlr8   r4                      ; part nn
            mov.l   #vsend,r0
            jsr     @r0
            mov     r10,r5
            bra     x_ret
            nop
            .pool
; ---- 1-byte table ----
x_tab:      mov.l   #TABLE1_TAB,r1
xt_loop:    mov.b   @r1,r0
            cmp/eq  #-1,r0                  ; 0xff ends the table
            bt.far  x_ret
            extu.b  r0,r0
            cmp/eq  r8,r0
            bf      xt_next
            mov.b   @(1,r1),r0
            extu.b  r0,r2
            mov     r9,r0
            shlr8   r0
            cmp/eq  r2,r0
            bt      xt_mid
            mov     r2,r0
            cmp/eq  #0xff,r0
            bf      xt_next
xt_mid:     mov.b   @(2,r1),r0
            extu.b  r0,r2
            mov     r9,r0
            and     #0xff,r0
            cmp/eq  r2,r0
            bt      xt_hit
xt_next:    bra     xt_loop
            add     #8,r1
xt_hit:     mov.b   @(6,r1),r0
            extu.b  r0,r5
            mov     r10,r4
            mov     r1,r2
            bsr     xform
            nop
            mov     r0,r7
            mov.b   @(3,r2),r0
            extu.b  r0,r4
            mov.b   @(4,r2),r0
            extu.b  r0,r5
            mov.b   @(5,r2),r0
            extu.b  r0,r6
            mov.b   @(1,r2),r0
            cmp/eq  #-1,r0                  ; mid 0xff: part-relative entry
            bf      xt_send
            mov     r4,r3                   ; part-relative: substitute the GS part address
            mov     r9,r4
            shlr8   r4
            bsr     part_gs
            nop
            mov     r0,r4
            or      r1,r5
xt_send:    bsr     dt1_1
            nop
            bra     x_ret
            nop
            .pool

; ===== cc94: 0x207d4e の XG の旗の読み (0x21d622 の代わり)。r4 = 値、r5 = チャンネルのパートの並び。r0 = XG の旗を返す =====
cc94:       mov.l   #XGFLAG,r1
            mov.w   @r1,r0
            tst     r0,r0
            bt      c9_out                  ; GS: そのまま (ファームが Delay Send に書く)
            sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov     r4,r10
            mov.l   @r5,r9                  ; 最初のパート
c9_loop:    tst     r9,r9
            bt      c9_done
            mov.w   #0x39e,r0
            mov.b   @(r0,r9),r0
            tst     #8,r0                   ; 受信の検査 (GS の 0x207d7a と同じ)
            bt      c9_next
            mov.w   #0x412,r0
            mov     r10,r1
            mov.b   r1,@(r0,r9)             ; GS と同じ所に (SysEx 08 nn 14 もここに書かれる)
            mov.b   @(15,r9),r0
            extu.b  r0,r4                   ; パートの通し番号
            mov.l   #PARTTAB,r1             ; XG のパート nn = PARTTAB で同じ番号の位置
            mov     #0,r8
c9_find:    mov     r8,r0
            mov.b   @(r0,r1),r0
            extu.b  r0,r0
            cmp/eq  r4,r0
            bt      c9_hit
            add     #1,r8
            mov     #64,r0
            cmp/hs  r0,r8
            bf      c9_find
            bra     c9_next
            nop
c9_hit:     mov     r8,r4
            bsr     vsend
            mov     r10,r5
c9_next:    mov.w   #0x25c,r0
            bra     c9_loop
            mov.l   @(r0,r9),r9
c9_done:    mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            mov     #1,r0
c9_out:     rts
            nop
            .pool
; ===== vsend: r4 = XG パート nn、r5 = Variation Send。送りを覚え、ディレイ系なら Delay Send、ほかは apply_all =====
vsend:      sts.l   pr,@-r15
            mov.l   r11,@-r15
            mov.l   r8,@-r15
            mov.l   #STATE,r11
            mov     r5,r8
            mov     #63,r0
            and     r4,r0
            mov.l   #SENDS,r1
            mov.b   r8,@(r0,r1)
            mov.b   @(8,r11),r0
            tst     r0,r0
            bt      vs_fx
            bsr     part_gs                 ; delay family: Delay Send 40 1x 2C
            nop
            mov     r0,r4
            mov     r1,r5
            add     #0x10,r5
            mov     #0x2c,r6
            bsr     dt1_1
            mov     r8,r7
            bra     vs_ret
            nop
vs_fx:      bsr     apply_all
            nop
vs_ret:     mov.l   @r15+,r8
            mov.l   @r15+,r11
            lds.l   @r15+,pr
            rts
            nop
            .pool
; ===== amt_param: r4 = 種類、r5 = k、r6 = 値 (r11 = STATE)。SYSTEM つなぎで k が量のつまみなら r0 = 1 (出さない) =====
amt_param:  mov.b   @(2,r11),r0
            tst     r0,r0
            bt      ap_no                   ; insertion: そのまま
            mov.l   #AMT_TAB,r1
            mov     r4,r0
            mov.b   @(r0,r1),r0
            extu.b  r0,r3                   ; mode << 5 | p
            tst     r3,r3
            bt      ap_no                   ; 量のつまみ無し
            sts.l   pr,@-r15
            mov.l   r5,@-r15
            bsr     fx_entry                ; r0 = 表の項目 (r4 から)
            nop
            mov.l   @r15+,r5
            lds.l   @r15+,pr
            add     r5,r0
            mov.b   @(3,r0),r0              ; pmap[k-1]
            and     #0x1f,r0
            mov     r0,r2
            mov     r3,r0
            and     #0x1f,r0
            cmp/eq  r2,r0
            bf      ap_no
            mov     r3,r0
            shlr2   r0
            shlr2   r0
            shlr    r0
            cmp/eq  #2,r0
            bf      ap_yes                  ; Balance / Mix: 出さない
            mov     #127,r1                 ; Drive: 値を覚えて計算し直す
            cmp/hi  r1,r6
            bf      ap_d
            mov     r1,r6
ap_d:       mov     r6,r0
            mov.b   r0,@(10,r11)
            mov     #-1,r0
            mov.b   r0,@(11,r11)
            sts.l   pr,@-r15
            bsr     apply_all
            nop
            lds.l   @r15+,pr
ap_yes:     rts
            mov     #1,r0
ap_no:      rts
            mov     #0,r0
            .pool
; ===== apply_all (r11 = STATE): 量を計算して出し、送りのあるパートに EFX を挿す / 外す (変わったものだけ) =====
apply_all:  sts.l   pr,@-r15
            mov.l   r8,@-r15
            mov.l   r9,@-r15
            mov.l   r10,@-r15
            mov     #0,r10                  ; r10 = 送りで挿してよいか
            mov.b   @(6,r11),r0
            cmp/eq  #1,r0
            bf.far  aa_sw                   ; EFX は Variation のものでない
            mov.b   @(8,r11),r0
            tst     r0,r0
            bf.far  aa_sw                   ; ディレイ系
            mov.b   @(2,r11),r0
            tst     r0,r0
            bt.far  aa_sw                   ; insertion つなぎ
            mov.l   #SENDS,r1               ; いちばん大きい送り
            mov     #64,r2
            mov     #0,r3
aa_max:     mov.b   @r1+,r0
            extu.b  r0,r0
            cmp/hi  r3,r0
            bf      aa_max1
            mov     r0,r3
aa_max1:    dt      r2
            bf      aa_max
            tst     r3,r3
            bt.far  aa_sw                   ; 送りがどこにも無い: 量は出さない (挿すパートも無い)
            mov.b   @(9,r11),r0
            extu.b  r0,r0
            mulu.w  r3,r0
            sts     macl,r0                 ; 送り x Return
            shlr2   r0
            shlr2   r0
            shlr2   r0
            shlr    r0                      ; / 128
            mov     #127,r1
            cmp/hi  r1,r0
            bf      aa_c
            mov     r1,r0
aa_c:       mov.l   #CURVE_TAB,r1
            mov.b   @(r0,r1),r8
            extu.b  r8,r8                   ; r8 = F
            mov.b   @r11,r0
            extu.b  r0,r0
            mov.l   #AMT_TAB,r1
            mov.b   @(r0,r1),r9
            extu.b  r9,r9                   ; r9 = mode << 5 | p
            mov     r9,r0
            shlr2   r0
            shlr2   r0
            shlr    r0
            cmp/eq  #1,r0
            bt      aa_mix
            cmp/eq  #2,r0
            bt      aa_drv
            mov     #NONE_MIN,r1            ; 量のつまみ無し: F が足りるときだけ挿す
            cmp/hs  r1,r8
            movt    r10
            bra     aa_sw
            nop
aa_mix:     mov     #1,r10
            mov.b   @r11,r0                 ; 種類ごとの Mix の倍率 (/128、MIX_SCALE、既定 128。効果音の割合だけを下げる、第 112 回)
            extu.b  r0,r0
            mov.l   #MIX_TAB,r1
            mov.b   @(r0,r1),r1
            extu.b  r1,r1
            mulu.w  r1,r8
            sts     macl,r8
            shlr2   r8
            shlr2   r8
            shlr2   r8
            shlr    r8
            mov.b   @(11,r11),r0            ; 符号つきで読む (0xff = -1 と比べる)
            cmp/eq  #-1,r0
            bt      aa_mixL
            extu.b  r0,r0
            cmp/eq  r8,r0
            bt      aa_sw
            bra     aa_mix1
            nop
aa_mixL:    mov     #0x40,r4                ; はじめて: EFX Level 127 (Return は量に入れた。Level は原音ごと絞るので下げない)
            mov     #3,r5
            mov     #0x16,r6
            bsr     dt1_1
            mov     #127,r7
aa_mix1:    mov     r8,r0
            mov.b   r0,@(11,r11)
            mov     r9,r6
            mov     #0x1f,r0
            and     r0,r6
            add     #2,r6
            mov     #0x40,r4
            mov     #3,r5
            bsr     dt1_1
            mov     r8,r7
            bra     aa_sw
            nop
aa_drv:     mov     #DRIVE_MIN,r1           ; 効果音が原音より小さいなら挿さない
            cmp/hs  r1,r8
            bf.far  aa_sw                   ; r10 = 0 のまま
            mov     #1,r10
            mov.b   @(10,r11),r0
            extu.b  r0,r1
            cmp/eq  #0xff,r0
            bf      aa_drv1
            mov     #64,r1                  ; XG の値が来ていない: 64 を基に
aa_drv1:    mulu.w  r1,r8
            sts     macl,r0
            shlr2   r0
            shlr2   r0
            shlr2   r0                      ; P1 x F / 64
            cmp/hi  r1,r0
            bf      aa_drv2
            mov     r1,r0
aa_drv2:    mov.b   @r11,r1                 ; 種類ごとの Drive の倍率 (/128、DRV_SCALE。MU1000 と高い倍音の増え方を合わせる、第 112 回)
            extu.b  r1,r1
            mov.l   #DRV_TAB,r2
            add     r1,r2
            mov.b   @r2,r2
            extu.b  r2,r2
            mulu.w  r0,r2
            sts     macl,r0
            shlr2   r0
            shlr2   r0
            shlr2   r0
            shlr    r0
            mov     r0,r8
            mov.b   @(11,r11),r0
            extu.b  r0,r0
            cmp/eq  r8,r0
            bt      aa_sw
            mov     r8,r0
            mov.b   r0,@(11,r11)
            mov     r9,r6
            mov     #0x1f,r0
            and     r0,r6
            add     #2,r6
            mov     #0x40,r4
            mov     #3,r5
            bsr     dt1_1
            mov     r8,r7
aa_sw:      mov     #0,r9                   ; r9 = nn
aa_loop:    mov     #0,r8                   ; 挿すか
            tst     r10,r10
            bt      aa_want
            mov.l   #SENDS,r1
            mov     r9,r0
            mov.b   @(r0,r1),r0
            tst     r0,r0
            bt      aa_want
            mov.b   @(7,r11),r0             ; 挿入のパート (switch_to のもの) は触らない
            extu.b  r0,r0
            cmp/eq  r9,r0
            bt      aa_next
            mov     #1,r8
aa_want:    mov.l   #ONMAP,r1
            mov     r9,r0
            mov.b   @(r0,r1),r0
            cmp/eq  r8,r0
            bt      aa_next
            mov     r9,r0
            mov.b   r8,@(r0,r1)
            mov     r9,r4
            bsr     efx_switch
            mov     r8,r5
aa_next:    add     #1,r9
            mov     #64,r0
            cmp/hs  r0,r9
            bf      aa_loop
            mov.l   @r15+,r10
            mov.l   @r15+,r9
            mov.l   @r15+,r8
            lds.l   @r15+,pr
            rts
            nop
            .pool
'''


def build():
    t1, fx = tables()
    consts = dict(SENDS=SENDS, ONMAP=ONMAP, XGFLAG=XGFLAG, NONE_MIN=NONE_MIN, DRIVE_MIN=DRIVE_MIN, XG_CAE=XG_CAE, XG_CAA=XG_CAA, XG_CB8=XG_CB8, XG_HI=XG_HI, STATE=STATE, BUF=BUF, PART_EPILOGUE=PART_EPILOGUE,
                  DRUM07_NEXT=DRUM07_NEXT, GS_RESET=GS_RESET, DEVID=DEVID, PARSE=PARSE, QPOST=QPOST, SETFLAG=SETFLAG, FLAGOBJ=FLAGOBJ,
                  FLAGBIT=FLAGBIT, PARTTAB=PARTTAB, XGFX_ENTRY=XGFX_ENTRY, THRU_IDX=THRU_IDX, XTRA_PART=XTRA_PART, MAGIC_AT=MAGIC_AT, MAGIC=MAGIC,
                  CHO_FAM=CHO_FAM, CHO_LUT=CHO_LUT, CHO_RAM=CHO_RAM)
    src = SRC if XGON_POST is not None else SRC.replace('#XGON_POST', '#xgon_none')
    src = src if DLY_HOOK is not None else src.replace('#DLY_HOOK', '#xgon_none')
    src = src if DLY_LEVEL is not None else src.replace('#DLY_LEVEL', '#dly_lvl0')
    src = src if EFX_HOOK is not None else src.replace('#EFX_HOOK', '#xgon_none')
    src = src if VPARAM_HOOK is not None else src.replace('#VPARAM_HOOK', '#vp_none')
    src = src if CENTER_FN is not None else src.replace('#CENTER_FN', '#xf_center0')
    for k, v in (('XGON_POST', XGON_POST), ('DLY_HOOK', DLY_HOOK), ('DLY_LEVEL', DLY_LEVEL), ('EFX_HOOK', EFX_HOOK), ('VPARAM_HOOK', VPARAM_HOOK),
                 ('CENTER_FN', CENTER_FN)):
        if v is not None:
            consts[k] = v
    names = set(re.findall(r'#([A-Za-z_]\w*)', src)) - set(consts)
    # pass 1 with placeholders: code length and label positions; pass 2 with the real addresses (same length)
    code, labels = SA.assemble(ORG, _subst(src, dict(consts, **{n: 0x7fff0000 + 4 * i for i, n in enumerate(sorted(names))})))   # 別々の仮の値 (pool は同じ値をまとめる)
    addr = dict(labels)
    tab1 = ORG + (len(code) + 3) // 4 * 4
    addr['TABLE1_TAB'], addr['XGFX_TAB'] = tab1, tab1 + len(t1)
    addr['CURVE_TAB'] = tab1 + len(t1) + len(fx)
    addr['AMT_TAB'] = addr['CURVE_TAB'] + 128
    addr['DRV_TAB'] = addr['AMT_TAB'] + len(XGFX)
    addr['MIX_TAB'] = addr['DRV_TAB'] + len(XGFX)
    code2, labels2 = SA.assemble(ORG, _subst(src, dict(consts, **{n: addr[n] for n in names})))
    assert len(code2) == len(code) and labels2 == labels
    return code2 + b'\xff' * (tab1 - ORG - len(code2)) + t1 + fx + curve() + amt_table() + drv_table() + mix_table(), addr


def _subst(src, consts):
    for k, v in sorted(consts.items(), key=lambda kv: -len(kv[0])):
        src = src.replace('#' + k, '#%d' % v)
    out, n = [], 0
    for line in src.split('\n'):                   # bt.far / bf.far L -> the inverse branch over 'bra L ; nop'
        m = re.match(r'(\s*)(bt|bf)\.far\s+(\w+)\s*(;.*)?$', line)
        if m:
            n += 1
            inv = 'bf' if m.group(2) == 'bt' else 'bt'
            out += [f'{m.group(1)}{inv}      __far{n}', f'{m.group(1)}bra     {m.group(3)}', f'{m.group(1)}nop', f'__far{n}:']
        else:
            out.append(line)
    return '\n'.join(out)


def image_patches(img=None):
    img = img or open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    base = bytearray(img)
    for off, data in BF.image_patches(bytes(img)):             # the #31 layout this builds on
        base[off:off + len(data)] = data
    rd = lambda a, n: bytes(base[a - BASE:a - BASE + n])
    image, labels = build()
    assert all(b == 0xff for b in rd(ORG, len(image))), 'bridge area not free'
    L = lambda name: labels[name]
    out = [(ORG - BASE, image)]
    for at in BF.XG_STEPPER_POOLS[1:] + (FX_UNMATCHED_POOL,):
        out.append((at - BASE, L('skip').to_bytes(4, 'big')))
    out.append((BF.XG_STEPPER_POOL_NORESUME - BASE, L('noresume').to_bytes(4, 'big')))
    for i in BF.XG_HI_GAP:                                     # messages to unimplemented address highs: translate instead of ignoring
        out.append((BF.XG_HI_TABLE + 12 * i + 8 - BASE, L('noresume').to_bytes(4, 'big')))
    assert rd(PART_SKIP_AT, PART_SKIP_LEN) == PART_SKIP_OLD, rd(PART_SKIP_AT, PART_SKIP_LEN).hex()
    # 0x21dd1a: mov.l @(pool 0x21ddb8),r0 ; jmp @r0 ; nop ...   (pool word 0x21ddb8 = XG_STEPPER_POOLS[0], read only by this code now)
    disp = (BF.XG_STEPPER_POOLS[0] - ((PART_SKIP_AT + 4) & ~3)) // 4
    assert 0 <= disp < 256
    out.append((PART_SKIP_AT - BASE, (0xd000 | disp).to_bytes(2, 'big') + bytes.fromhex('402b0009') + b'\x00\x09' * 7))
    out.append((BF.XG_STEPPER_POOLS[0] - BASE, L('part_skip').to_bytes(4, 'big')))
    assert rd(DRUM07_AT, 12) == DRUM07_OLD, rd(DRUM07_AT, 12).hex()
    out.append((DRUM07_AT - BASE, bytes.fromhex('d001402b0009') + L('drum07').to_bytes(4, 'big')))     # mov.l @(0x21ef60),r0 ; jmp @r0 ; nop ; .long drum07
    for at in XGON_RESET_POOLS:
        assert rd(at, 4) == GS_RESET.to_bytes(4, 'big'), hex(at)
        out.append((at - BASE, L('xgon_init').to_bytes(4, 'big')))
    assert rd(PART_IGNORE_POOL, 4) == BF.XG_IGNORE.to_bytes(4, 'big') and rd(PART_IGNORE_AT, 6) == bytes.fromhex('d027a00a0009')
    out.append((PART_IGNORE_AT + 2 - BASE, bytes.fromhex('402b')))          # mov.l @(0x21ddb4),r0 ; jmp @r0: part parameters 69-7F (Pitch EG, Velocity
    out.append((PART_IGNORE_POOL - BASE, L('part_skip').to_bytes(4, 'big')))   # Limit) and parts 64 and up go through xlate like the direct entries
    assert rd(FX_UNMATCHED_POOL, 4) == BF.XG_IGNORE.to_bytes(4, 'big')
    assert rd(FX_UNMATCHED_AT, 6) == bytes.fromhex('d005000b0009'), rd(FX_UNMATCHED_AT, 6).hex()
    out.append((FX_UNMATCHED_AT + 2 - BASE, bytes.fromhex('402b')))     # the 02 handler's unmatched exit: jmp @r0 instead of rts, so the first byte is translated too
    assert rd(CC94_POOL, 4) == CC94_OLD.to_bytes(4, 'big')
    out.append((CC94_POOL - BASE, L('cc94').to_bytes(4, 'big')))         # CC94: XG のときは Variation Send として (第 107 回)
    return out


def script_lines(img=None):
    return [f'progpatch {off:x} ' + ' '.join(f'{b:02x}' for b in data) for off, data in image_patches(img)]


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--size':
        image, labels = build()
        print(len(image), 'bytes;', {k: hex(v) for k, v in labels.items()})
    else:
        print('\n'.join(script_lines()))
