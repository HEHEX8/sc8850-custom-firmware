#!/usr/bin/env python3
"""All program-ROM modifications of the custom firmware beyond the DC fix, applied together:
  speed-ups (tools/custom/sc8850_speedup.py), SERV's hot code run from on-chip RAM (tools/custom/sc8850_servram.py),
  XG mode kept during panel use (tools/custom/sc8850_xgkeep.py),
  system mode shown on the play screen (tools/custom/sc8850_modedisp.py), lighter meter refresh (tools/custom/sc8850_dispfast.py),
  table-based x / 6 in the LCD drawing primitives (tools/custom/sc8850_drawfast.py), row-wise rectangles
  (tools/custom/sc8850_rectfast.py), a custom start-up screen after the stock logo (tools/custom/sc8850_splash.py), level meters at 40
  updates a second (tools/custom/sc8850_meterfps.py), fixes for bugs #10, #4, #17, #20, #25, #26 and the XG-mode bugs #31-#33 (tools/custom/sc8850_bugfix.py), ALL-screen meter bars written
  directly (tools/custom/sc8850_allmeter.py) and its title redrawn only when changed (tools/custom/sc8850_hdrskip.py), play-screen
  meter bars drawn in one pass (tools/custom/sc8850_playmeter.py), PRON's request handling without its pointless copies
  (tools/custom/sc8850_pronfast.py), extra display SysEx addresses for partial / compressed bitmap updates
  (tools/custom/sc8850_bitmapfx.py), class-compliant USB MIDI descriptors in the USB sub-MCU's program (tools/custom/sc8850_usbmidi.py), cheaper USB-MIDI
  input (tools/custom/sc8850_usbfast.py), the voice-stealing hang fix (tools/custom/sc8850_notefix.py), the XG -> GS bridge for the XG
  parameters the firmware ignores (tools/custom/sc8850_xgbridge.py: Variation / Insertion effects onto the EFX, chorus / reverb / EQ parameters, sends), and the XG extras without a GS counterpart (tools/custom/sc8850_xgextra.py: Velocity Limit, Pitch EG, drum per-key Pitch Fine / Cutoff / Resonance / EG),
  the round 70 fixes for #22 / #24 (EFX order) and #35 (a boot-time post to a queue that does not exist) (tools/custom/sc8850_bugfix2.py),
  the parametric EQ records regenerated for the displayed frequencies (#19, tools/custom/sc8850_peqfix.py),
  the program-flash update over USB (tools/custom/sc8850_usbflash.py, display SysEx 30 xx xx through the bitmapfx stub),
  part level meters and input stall counts out over USB (tools/custom/sc8850_meterout.py, 30 0E / 30 0F through that handler),
  cheaper USB-MIDI output (tools/custom/sc8850_usbout.py),
  a faster GS reset (tools/custom/sc8850_resetfast.py: long copies in place of the ROM's byte copy, the drum-set copy cloned,
  the 0xff fill and the part clear in longs),
  chorus and delay both on ports C / D (tools/custom/sc8850_sendlend.py: idle part cells lent to parts that need both, #41),
  EFX の切り替えを速く (tools/custom/sc8850_efxwait.py: 設定の空ループを実時間で打ち切る、tools/custom/sc8850_efxswitch.py: 切り替え中は
  待ちを飛ばし、上げ下げを一気に (出力は 4 ずつ)、段階 1 / 5 の刻みを 1 に。厚い曲で EFX の切り替えが 1 秒ほど無音になる),
  ASGN のスタックを内蔵 RAM に戻す (tools/custom/sc8850_stackfit.py: 内蔵 RAM の PRON / SERV のスタックを測った量に詰める)、
  XG の音色・キットの選び方を MU に近く (tools/custom/sc8850_xgbank.py: msb 64 / 65 をユーザー音色に回さない、SysEx の MSB 64 を SFX に、
  MSB 126 のキットを表で。#10 の stub を差し替える。開発版だけ、データ ROM の xg2 と組む)、
  XG の Reverb を MU1000 に合わせる (tools/custom/sc8850_xgrev.py: 種類の表、P1 の表、種類ごとの大きさ。開発版だけ)。
  XG の Chorus を MU1000 に合わせる (tools/custom/sc8850_xgcho.py: 種類ごとの値、P1〜P4 の換算の表、Return の倍率、XG On で CHORUS1。開発版だけ)。
  ALL モードの INST MAP をその機種として鳴らす (tools/custom/sc8850_mapcap.py: CC#32 = 1〜4 が TONE MAP-0 より大きければ TONE MAP-0 に下げる。開発版だけ)。

    local/venv/bin/python tools/custom/sc8850_mods.py --lines > patch.txt      (xptrace progpatch lines)
    local/venv/bin/python tools/custom/sc8850_mods.py IN.bin OUT.bin            (e.g. on the Build 0004 image)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_allmeter as AM  # noqa: E402
import sc8850_bitmapfx as BX  # noqa: E402
import sc8850_bugfix as BF  # noqa: E402
import sc8850_hdrskip as HS  # noqa: E402
import sc8850_dispfast as DF  # noqa: E402
import sc8850_drawfast as DR  # noqa: E402
import sc8850_rectfast as RF  # noqa: E402
import sc8850_meterfps as MF  # noqa: E402
import sc8850_modedisp as MD  # noqa: E402
import sc8850_playmeter as PM  # noqa: E402
import sc8850_pronfast as PF  # noqa: E402
import sc8850_servram as SR  # noqa: E402
import sc8850_speedup as SU  # noqa: E402
import sc8850_splash as SP  # noqa: E402
import sc8850_usbmidi as UM  # noqa: E402
import sc8850_usbfast as UF  # noqa: E402
import sc8850_notefix as NF  # noqa: E402
import sc8850_xgkeep as XK  # noqa: E402
import sc8850_xgbridge as XB  # noqa: E402
import sc8850_xgextra as XE  # noqa: E402
import sc8850_bugfix2 as B2  # noqa: E402
import sc8850_bugfix3 as B3  # noqa: E402
import sc8850_bugfix4 as B4  # noqa: E402
import sc8850_peqfix as PQ  # noqa: E402
import sc8850_usbflash as UFL  # noqa: E402
import sc8850_meterout as MO  # noqa: E402
import sc8850_usbout as UO  # noqa: E402
import sc8850_resetfast as RS  # noqa: E402
import sc8850_sendlend as SL  # noqa: E402
import sc8850_romdump as RD  # noqa: E402
import sc8850_efxswitch as ES  # noqa: E402
import sc8850_stackfit as SF  # noqa: E402
import sc8850_bootretry as BR  # noqa: E402
import sc8850_slotskip as SK  # noqa: E402
import sc8850_notefast as NQ  # noqa: E402
import sc8850_obefast as OB  # noqa: E402
import sc8850_xgbank as XG  # noqa: E402
import sc8850_xgrev as XR  # noqa: E402
import sc8850_xgcho as XC  # noqa: E402
import sc8850_xgvar as XV  # noqa: E402
import sc8850_xgvol as XVOL  # noqa: E402
import sc8850_xgdisp as XDISP  # noqa: E402
import sc8850_xgnrpn as XNRPN  # noqa: E402
import sc8850_xginit as XINIT  # noqa: E402
import sc8850_mapcap as MCAP  # noqa: E402

BASE = 0x200000


def patches(img, splash=None, splash_ms=SP.SHOW_MS, generic=False, romdump=False):
    """splash: 160 x 64 bool image (None: the text placeholder of tools/custom/sc8850_splash.py); splash_ms: shown until this
    many ms after the program's first LCD flush.
    generic: 汎用版 (専用ソフト向けの実装を抜く)。8850SEQ 用のメーター・回数の出力 (sc8850_meterout.py) を入れず、
    USB 書き換えは書き換えの 5 命令だけ (解析の道具用の BENCH・DIAG・PEEK / POKE・LSP の読み書きと起動計時を入れない)。
    液晶ビットマップの差分表示 (sc8850_bitmapfx.py の 20 1n / 21 / 22) も入れない。2026-12-16 からの方針 (ユーザー): 専用の SysEx を送らないと
    働かないものは抜く。ALL モードの仕様変更 (mapcap、30 11 は抜く)・ROM の吸い出し・USB の書き換え・起動画面 (改造 ROM であることの表示) は入れる。
    遅れの改良 (0094〜0104) は 2026-10-21 に実機で確かめて汎用版にも入れる。起動の時間切れ (sc8850_bootretry.py) は開発機の GP0 → RESET の
    ダイオードが前提なので開発版だけ。
    USB の VID:PID は開発版・汎用版とも Roland の 0582:0003 のまま (sc8850_usbmidi.GENERIC_VID_PID、2026-10-19 に開発版もそろえた)。
    romdump: ROM 吸い出し版。USB 書き換えの振り分けに命令 16 (sc8850_romdump.py) を足す。"""
    out = list(SU.patches(img))
    su = bytearray(img)                      # SERV's hot code is relocated from the speed-up-patched image
    for a, d in out:
        su[a - BASE:a - BASE + len(d)] = d
    sr = [(BASE + o, d) for o, d in SR.image_patches(bytes(su))]
    out = [(a, d) for a, d in out if not (SR.NOTE_PATH and not SR.DA0 and a == 0x21f650 and len(d) == 4) and not (SR.P716C and a == 0x21f2b0 and len(d) == 4)] + sr   # voice のコピーは servram の部分コピーへ   # 枠のループのコピーの呼び先は servram の値 (2026-10-21。DA0 のときは fastcopy のフラッシュの COPY68 のまま)
    out += [(BASE + o, d) for o, d in XK.image_patches()]
    MD.ROUTINE_TARGET = MCAP.modedraw_addr(romdump, generic)   # 規格の表示は mapcap の modedraw から (上限のとき反転、第 117 回。2026-12-16 から汎用版にも)
    out += [(BASE + o, d) for o, d in MD.image_patches()]
    out += [(BASE + o, d) for o, d in DF.image_patches()]
    out += [(BASE + o, d) for o, d in DR.image_patches(bytes(img))]
    out += [(BASE + o, d) for o, d in RF.image_patches(bytes(img))]
    if not os.environ.get('MODS_NO_DEV'):   # 起動画面 (2026-12-16 から汎用版にも: 改造 ROM であることの表示、local/firmware/splash/splash_generic.pbm)。MODS_NO_DEV=1: 開発用の常駐分を抜いて比べる (2026-10-21)
        out += [(BASE + o, d) for o, d in SP.image_patches(bytes(img), splash, splash_ms)]
    tmp = bytearray(img)                     # the meter-rate stub calls the play-screen meter through the mode display hook
    for a, d in out:
        tmp[a - BASE:a - BASE + len(d)] = d
    out += [(BASE + o, d) for o, d in MF.image_patches(bytes(tmp))]
    XB.CHO_CALIB, XB.XGON_POST, XB.DLY_HOOK, XB.DLY_LEVEL, XC.XGON_NEXT, XB.DRV_SCALE, XB.EFX_HOOK, XB.VPARAM_HOOK, XB.MIX_SCALE, XB.CENTER_FN = False, None, None, None, None, {}, None, None, {}, None
    no_xg = bool(os.environ.get('MODS_NO_XG'))   # XG の改造 (橋渡し・XG の追加・選び方・校正) だけを抜く (2026-10-22、純正の XG との聞き比べ用。#31〜#34 の修正は残す)
    if not no_xg:                            # 2026-10-23 から汎用版にも (G0006、データ ROM の差分と組む)
        XC.enable()                          # 橋渡しの Chorus の P1〜P4 を表引きに、XG On のあとに CHORUS1 (2026-10-22、開発版だけ)
        XV.enable()                          # Variation の Delay 系を種類ごとの値に、XG On のあとに DELAY L,C,R (2026-10-22、開発版だけ)
        XVOL.enable()                        # XG モードの CC7 の倍率: XG On で覚えた値を 100 に (XC → XVOL → XV の順に続く)
    bf = BF.image_patches(bytes(img))
    xb, xe = ([], []) if no_xg else (XB.image_patches(bytes(img)), XE.image_patches(bytes(img)))
    xd = [] if no_xg else XDISP.image_patches(bytes(img))   # XG の表示メッセージ (06 / 07) を液晶へ (2026-10-22、上位 03〜07 の項目を橋渡しから取る)
    xd += [] if no_xg else XNRPN.image_patches(bytes(img))   # XG だけのドラムの NRPN (14〜17 / 19) を XG の SysEx に (2026-10-23)
    xd += [] if no_xg else XINIT.image_patches(bytes(img))   # UTIL > INIT に Initialize XG (2026-10-23)
    xg = [] if no_xg else XG.image_patches(bytes(img)) + XR.image_patches(bytes(img)) + XC.image_patches(bytes(img)) + XV.image_patches(bytes(img)) + XVOL.image_patches(bytes(img))   # XG の選び方と Reverb / Chorus の校正 (2026-10-21〜。2026-10-23 から汎用版にも)
    spans = lambda ps: [(o, o + len(d)) for o, d in ps]
    hit = lambda o, d, sp: any(o < e and o + len(d) > s for s, e in sp)
    out += [(BASE + o, d) for o, d in xg]
    out += [(BASE + o, d) for o, d in bf if not hit(o, d, spans(xb) + spans(xe) + spans(xg))]   # the bridge replaces the #31 stepper pool words and the
    out += [(BASE + o, d) for o, d in xb if not hit(o, d, spans(xe) + spans(xd))]                # direct-entry skip block; the extras the bridge's XG On pools
    out += [(BASE + o, d) for o, d in xe]
    out += [(BASE + o, d) for o, d in xd]
    if True:                                 # ALL モードの INST MAP をその機種として鳴らす (2026-10-25。2026-12-16 から汎用版にも、ただし外からの切り替え 30 11 は汎用版の振り分けにない)
        out += [(BASE + o, d) for o, d in MCAP.image_patches(bytes(img), romdump, generic)]
    out += [(BASE + o, d) for o, d in AM.image_patches(bytes(img))]
    out += [(BASE + o, d) for o, d in HS.image_patches(bytes(img))]
    out += [(BASE + o, d) for o, d in PM.image_patches(bytes(img))]
    out += [(BASE + o, d) for o, d in PF.image_patches(bytes(img))]
    out += [(BASE + o, d) for o, d in BX.image_patches(bytes(img), generic)]
    out += [(BASE + o, d) for o, d in UM.image_patches(bytes(img), vid=UM.GENERIC_VID_PID[0], pid=UM.GENERIC_VID_PID[1])]  # Roland の番号のまま
    UF.FAST_NOTE = NQ.fast_addr()            # ノート・オン / オフの近道 (2026-10-21、sc8850_notefast.py。実機で確かめて汎用版にも)
    out += [(BASE + o, d) for o, d in UF.image_patches(bytes(img))]
    nft = [(BASE + o, d) for o, d in SR.nf_table_patches(bytes(su))]   # notefix の表は内蔵 RAM の速い道へ (servram の NOTE_PATH、2026-10-21)
    out += [(BASE + o, d) for o, d in NF.image_patches(bytes(img)) if not any(BASE + o == a for a, _ in nft)] + nft
    out += [(BASE + o, d) for o, d in B2.image_patches(bytes(img))]
    out += [(BASE + o, d) for o, d in B3.image_patches(bytes(img))]   # 確定した不具合の第 3 束 (#21 ほか、2026-12-16)
    out += [(BASE + o, d) for o, d in PQ.image_patches(bytes(img))]
    out += [(BASE + o, d) for o, d in UFL.image_patches(bytes(img), generic, romdump)]
    if not generic:                          # 起動時のサブ MCU との挨拶に時間切れと立ち上げ直し (usbflash の DIAG の起動の stub から、2026-10-21)
        import sc8850_usbflash as _UFL
        assert _UFL.BOOT_CALL == BR.ORG
        out += [(BASE + o, d) for o, d in BR.image_patches(bytes(img))]
    if romdump:
        out += [(BASE + o, d) for o, d in RD.image_patches(bytes(img), generic)]
    out += [(BASE + o, d) for o, d in RS.image_patches(bytes(img))]
    out += [(BASE + o, d) for o, d in SL.image_patches(bytes(img))]
    out += [(BASE + o, d) for o, d in ES.build_patches(bytes(img))]   # EFX の切り替えを速く: 空ループを実時間で打ち切り、切り替え中は飛ばす (2026-10-20)
    assert sum(1 for a, d in out if a == B4.CP_POOL and len(d) == 4) == 1   # 確定した不具合の第 4 束 (#27 / #43、2026-12-16): 写しの呼び先の定数 0x206728 は
    out = [(a, d) for a, d in out if not (a == B4.CP_POOL and len(d) == 4)]   # resetfast も替える (速い写し) ので、そちらを外して bugfix4 の cpstub (中から速い写しへ飛ぶ) に
    out += [(BASE + o, d) for o, d in B4.image_patches(bytes(img))]
    tmp = bytearray(img)
    for a, d in out:
        tmp[a - BASE:a - BASE + len(d)] = d
    out = [(a, d) for a, d in out if not (a in SR.DRAW_LITERALS and len(d) == 4)]   # the '!' overlay chains behind the mode display's stubs
    sf = [(BASE + o, d) for o, d in SF.image_patches(bytes(img))]   # ASGN のスタックを内蔵 RAM に戻す (servram の表の値を差し替え、2026-10-21)
    sfa = {a for a, _ in sf}
    out = [(a, d) for a, d in out if a not in sfa] + sf
    if not os.environ.get('MODS_NO_SLOTSKIP'):   # (実機で確かめて汎用版にも、2026-10-21) SERV の変化のない枠の処理を飛ばす (2026-10-21、sc8850_slotskip.py): 頭の跳び先の定数は fastcopy の書き込みの中で差し替える
        (co, cd), (lo, ld) = SK.image_patches(bytes(img))
        hit = [k for k, (a, d) in enumerate(out) if a <= BASE + lo and BASE + lo + 4 <= a + len(d)]
        assert len(hit) == 1
        a, d = out[hit[0]]
        assert int.from_bytes(d[BASE + lo - a:BASE + lo - a + 4], 'big') == 0x2b4180
        out[hit[0]] = (a, d[:BASE + lo - a] + ld + d[BASE + lo - a + 4:])
        out.append((BASE + co, cd))
    if True:                                 # サブ MCU の OBE 割り込みの速い道 (2026-10-21、sc8850_obefast.py。エミュでは確かめられない、実機で確かめて汎用版にも)
        tmp_ob = bytearray(img)
        for a, d in out:
            tmp_ob[a - BASE:a - BASE + len(d)] = d
        out += [(BASE + o, d) for o, d in OB.image_patches(bytes(tmp_ob))]
    late = [(BASE + o, d) for o, d in SR.late_patches(bytes(tmp))]
    out = [(a, d) for a, d in out if not any(a == la and len(d) == len(ld) for la, ld in late)] + late   # 内蔵 RAM の像は最後の像で作り直したものに
    tmp = bytearray(img)                     # the USB output's SCRX flag chains behind usbfast's flag stub
    for a, d in out:
        tmp[a - BASE:a - BASE + len(d)] = d
    uo = [(BASE + o, d) for o, d in UO.image_patches(bytes(tmp))]
    out = [(a, d) for a, d in out if a not in {x for x, _ in uo}] + uo
    if True:                                 # 近道の本体と、SCRX の待ちの包み (定数 0x25a6c4 は usbout の書き込みの中で差し替える: usbout の後に)
        (qo, qd), (wo, wd) = NQ.image_patches(bytes(img))
        out.append((BASE + qo, qd))
        hit = [k for k, (a, d) in enumerate(out) if a <= BASE + wo and BASE + wo + 4 <= a + len(d)]
        if hit:
            a, d = out[hit[0]]
            assert int.from_bytes(d[BASE + wo - a:BASE + wo - a + 4], 'big') == NQ.SCRX_WAIT
            out[hit[0]] = (a, d[:BASE + wo - a] + wd + d[BASE + wo - a + 4:])
        else:
            out.append((BASE + wo, wd))
    if not generic and not os.environ.get('MODS_NO_DEV'):
        tmp = bytearray(img)                 # the level / count output chains behind the meter-rate stub on MAIN's tick
        for a, d in out:
            tmp[a - BASE:a - BASE + len(d)] = d
        mo = [(BASE + o, d) for o, d in MO.image_patches(bytes(tmp), romdump)]
        out = [(a, d) for a, d in out if a not in {x for x, _ in mo}] + mo
    spans = sorted((a, a + len(d)) for a, d in out)
    assert all(b[0] >= a[1] for a, b in zip(spans, spans[1:])), 'overlapping patches'
    for a, d in out:
        if 0x2b4000 <= a < 0x2e0000:
            assert all(x == 0xff for x in img[a - BASE:a - BASE + len(d)]), f'{a:x} not free'
    return out


def apply(img, splash=None, splash_ms=SP.SHOW_MS, generic=False, romdump=False):
    img = bytearray(img)
    for a, d in patches(img, splash, splash_ms, generic, romdump):
        img[a - BASE:a - BASE + len(d)] = d
    return img


if __name__ == '__main__':
    if sys.argv[1:2] == ['--lines']:
        import sc8850_fastparam as FP
        img = FP.rom()
        for a, d in patches(img):
            for k in range(0, len(d), 64):
                print(f'progpatch {a - BASE + k:x} ' + ' '.join(f'{b:02x}' for b in d[k:k + 64]))
    else:
        open(sys.argv[2], 'wb').write(apply(open(sys.argv[1], 'rb').read()))
