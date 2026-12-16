#!/usr/bin/env python3
"""Builds instruments/SysEx.json, the SysEx address dictionary shared by all
profiles (Roland DT1 messages of every model, universal messages).

Sources:
- GS: rows extracted from the SC-8850 owner's manual (MIDI implementation,
  parameter address map p.235-240), a superset of SC-55/88/88Pro, in
  local/definitions/sc8850_address_map.txt ("ADDRESS|SIZE|DATA RANGE|PARAMETER|FORMAT"),
  plus user instrument / user drum set / voice reserve from the VE-GS Pro
  MIDI implementation.
- MT-32, SD-90, JV-1080: area maps from their MIDI implementations.
- XG (4C) / MU native (49): local/definitions/xg_address_map.txt, extracted from the
  MU1000/MU2000 owner's manual by tools/rom/extract_mu2000_map.py.

Usage: make_sysex.py local/definitions/sc8850_address_map.txt instruments/SysEx.json

Address letters are wildcards (hex digits are literal):
x = GS part block (0-F), m = drum map, r = note number, n = block,
k = user bank (variation 64/65), u = user drum set, p = program, z = ignored;
Yamaha: q = part (0-63), s = drum setup, j = A/D part.
"""
import json, re, sys

JA = {  # readable names for frequently used parameters
    "SYSTEMMODESET": "システム・モード (GS リセット)", "MODESET": "GS リセット",
    "MASTERTUNE": "マスター・チューン", "MASTERVOLUME": "マスター・ボリューム",
    "MASTERKEY-SHIFT": "マスター・キーシフト", "MASTERPAN": "マスター・パン",
    "PATCHNAME": "パッチ名", "REVERBMACRO": "リバーブ・タイプ", "REVERBCHARACTER": "リバーブ・キャラクター",
    "REVERBPRE-LPF": "リバーブ Pre-LPF", "REVERBLEVEL": "リバーブ・レベル", "REVERBTIME": "リバーブ・タイム",
    "REVERBDELAYFEEDBACK": "リバーブ・ディレイ・フィードバック", "REVERBPREDELAYTIME": "リバーブ・プリディレイ",
    "CHORUSMACRO": "コーラス・タイプ", "CHORUSPRE-LPF": "コーラス Pre-LPF", "CHORUSLEVEL": "コーラス・レベル",
    "CHORUSFEEDBACK": "コーラス・フィードバック", "CHORUSDELAY": "コーラス・ディレイ", "CHORUSRATE": "コーラス・レイト",
    "CHORUSDEPTH": "コーラス・デプス", "CHORUSSENDLEVELTOREVERB": "コーラス→リバーブ",
    "CHORUSSENDLEVELTODELAY": "コーラス→ディレイ", "DELAYMACRO": "ディレイ・タイプ",
    "DELAYTIMECENTER": "ディレイ・タイム (C)", "DELAYLEVEL": "ディレイ・レベル", "DELAYFEEDBACK": "ディレイ・フィードバック",
    "EQLOWFREQ": "EQ Low 周波数", "EQLOWGAIN": "EQ Low ゲイン", "EQHIGHFREQ": "EQ High 周波数", "EQHIGHGAIN": "EQ High ゲイン",
    "EFXTYPE": "EFX タイプ", "TONENUMBER": "音色 (Bank MSB / Program)", "Rx.CHANNEL": "受信チャンネル",
    "USEFORRHYTHMPART": "ドラム・パート指定", "PITCHKEYSHIFT": "キーシフト", "PARTLEVEL": "パート・レベル",
    "PARTPANPOT": "パート・パン", "CHORUSSENDLEVEL": "コーラス・センド", "REVERBSENDLEVEL": "リバーブ・センド",
    "DELAYSENDLEVEL": "ディレイ・センド", "PITCHFINETUNE": "ファイン・チューン", "TONEMAPNUMBER": "音色マップ",
    "TONEMAP-0NUMBER": "音色マップ (SELECTED 時)", "EQON/OFF": "パート EQ", "OUTPUTASSIGN": "アウトプット・アサイン",
    "PARTEFXASSIGN": "パート EFX", "DRUMMAPNAME": "ドラム・マップ名", "PLAYNOTENUMBER": "ドラム: ピッチ",
    "LEVEL": "ドラム: レベル", "PANPOT": "ドラム: パン", "ASSIGNGROUPNUMBER": "ドラム: アサイン・グループ",
    "BENDPITCHCONTROL": "ベンド・レンジ", "ASSIGNMODE": "アサイン・モード", "MONO/POLYMODE": "モノ/ポリ",
    "TONEMODIFY1": "ビブラート・レイト", "TONEMODIFY2": "ビブラート・デプス", "TONEMODIFY3": "カットオフ",
    "TONEMODIFY4": "レゾナンス", "TONEMODIFY5": "アタック・タイム", "TONEMODIFY6": "ディケイ・タイム",
    "TONEMODIFY7": "リリース・タイム", "TONEMODIFY8": "ビブラート・ディレイ",
    "Rx.NOTEOFF": "ドラム: ノートオフ受信", "Rx.NOTEON": "ドラム: ノートオン受信",
    "VELOCITYSENSEDEPTH": "ベロシティ・センス・デプス", "VELOCITYSENSEOFFSET": "ベロシティ・センス・オフセット",
    "KEYBOARDRANGELOW": "キー・レンジ下限", "KEYBOARDRANGEHIGH": "キー・レンジ上限",
}
ENUMS = {
    "REVERBMACRO": ["Room 1", "Room 2", "Room 3", "Hall 1", "Hall 2", "Plate", "Delay", "Panning Delay"],
    "CHORUSMACRO": ["Chorus 1", "Chorus 2", "Chorus 3", "Chorus 4", "Feedback Chorus", "Flanger",
                    "Short Delay", "Short Delay (FB)"],
    "DELAYMACRO": ["Delay 1", "Delay 2", "Delay 3", "Delay 4", "Pan Delay 1", "Pan Delay 2", "Pan Delay 3",
                   "Pan Delay 4", "Delay to Reverb", "Pan Repeat"],
    "EQLOWFREQ": ["200 Hz", "400 Hz"], "EQHIGHFREQ": ["3 kHz", "6 kHz"],
    "USEFORRHYTHMPART": ["OFF (ノーマル)", "MAP1 (ドラム)", "MAP2 (ドラム)"],
    "OUTPUTASSIGN": ["OUTPUT-1", "OUTPUT-2", "OUTPUT-2L", "OUTPUT-2R"],
    "PARTEFXASSIGN": ["BYPASS", "EFX"],
    "TONEMAPNUMBER": ["SELECTED", "SC-55 MAP", "SC-88 MAP", "SC-88Pro MAP", "SC-8850 MAP"],
    "TONEMAP-0NUMBER": ["-", "SC-55 MAP", "SC-88 MAP", "SC-88Pro MAP", "SC-8850 MAP"],
    "ASSIGNMODE": ["SINGLE", "LIMITED-MULTI", "FULL-MULTI"],
    "MONO/POLYMODE": ["MONO", "POLY"],
    "SYSTEMMODESET": ["MODE-1 (GS リセット)"], "MODESET": ["GS リセット"],
}

# Roland model IDs (hex, after the device ID) -> format tag shown in the log.
# GS (42) and the GS display (45) are not tagged.
MODELS = {"42": None, "45": None, "16": "MT-32", "0048": "SD-90", "6A": "JV-1080", "14": "D-50"}

def p(model, address, label, size=1, fmt=None, desc=None, part=None):
    e = {"model": model, "address": address, "size": size, "name": label, "label": label,
         "format": fmt or {"type": "number"}}
    if desc: e["description"] = desc
    if part: e["part"] = part
    return e

OFFS = {"type": "offset", "center": 0x40, "unit": ""}

def gs_extras():
    out = [p("42", "400110", "ボイス・リザーブ", 16, {"type": "hex"},
             "パートごとの最大発音数 (BLOCK 0-F 順: Part 10, 1-9, 11-16)")]
    # user instrument (VE-GS Pro MI: 20 b0-bA pp, b = variation 64/65)
    names = ["ソース音色マップ", "ソース Bank MSB", "ソース Program", "ビブラート・レイト", "ビブラート・デプス",
             "カットオフ", "レゾナンス", "アタック・タイム", "ディケイ・タイム", "リリース・タイム", "ビブラート・ディレイ"]
    for i, n in enumerate(names):
        out.append(p("42", "20k%Xpp" % i, "ユーザー音色: " + n, 1, OFFS if i >= 3 else None))
    # user drum set (VE-GS Pro MI: 21 d1-dC rr)
    names = ["ピッチ", "レベル", "アサイン・グループ", "パン", "リバーブ・センド", "コーラス・センド",
             "ノートオフ受信", "ノートオン受信", "ディレイ・センド", "ソース・ドラムマップ", "ソース Program", "ソース・ノート"]
    for i, n in enumerate(names):
        fmt = {"type": "bool"} if i in (6, 7) else None
        out.append(p("42", "21u%Xrr" % (i + 1), "ユーザー・ドラム: " + n, 1, fmt))
    out.append(p("42", "21u0zz", "ユーザー・ドラムセット名", 12, {"type": "ascii"}))
    # parameter dump areas (bulk dump, SC-8850 MI)
    for base, name in (("4", "A"), ("5", "B"), ("6", "C"), ("7", "D")):
        out.append(p("42", base + "8zzzz", "バルク・ダンプ: システム/パッチ " + name, 1, {"type": "hex"}))
        out.append(p("42", base + "9zzzz", "バルク・ダンプ: ドラム・セットアップ " + name, 1, {"type": "hex"}))
    out.append(p("42", "28zzzz", "バルク・ダンプ: ユーザー音色", 1, {"type": "hex"}))
    out.append(p("42", "29zzzz", "バルク・ダンプ: ユーザー・ドラムセット", 1, {"type": "hex"}))
    out.append(p("42", "08zzzz", "バルク・ダンプ: セットアップ", 1, {"type": "hex"}))
    return out

def gs_analysis(params):
    """SC-8850 facts from this project's firmware analysis (local/definitions/SC-8850_MIDI.json, ROM parameter
    table + emulator probes; the same facts tools/rom/make_domino_definition.py uses): the parameters the manual
    leaves out, and notes on documented ones where the firmware does something the manual does not say.
    Skipped when the analysis file is not on this machine."""
    import os
    path = os.path.join(os.path.dirname(__file__), "..", "..", "local", "definitions", "SC-8850_MIDI.json")
    if not os.path.exists(path):
        print("analysis not found, manual table only:", path)
        return params
    analysis = {e["address"] for e in json.load(open(path, encoding="utf-8"))["rolandSysEx"]["undocumented"]}
    new = [  # (analysis address, our address, label, size, format, description)
        ("0C1000", "0C1000", "パネル M.Tune", 4, {"type": "tune4"},
         "本体パネルのマスター・チューン (取説に記載なし)。0018H-07E8H = -100.0〜+100.0 セント (0400H = 0)、範囲外は端に丸め。"
         "40 00 00 にも書き込まれ、GS リセット / GM オンは 40 00 00 をこの値に戻す (GS リセットでは戻らない)。"),
        ("404X19", "404x19", "パートのオン/オフ", 1, {"type": "enum", "values": ["オフ (消音)"] + ["オン"] * 127},
         "取説に記載なし。00H でこのパートを即座に消音 (鳴っている音も)、01H-7FH でオン。"),
        ("41MFRR", "41mFrr", "ドラム: Chorus / Delay 送り切替", 1, {"type": "enum", "values": ["Chorus", "Delay"] + ["Delay"] * 126},
         "取説に記載なし。この楽器のセンドを Chorus (00H) と Delay (01H 以上) のどちらに効かせるか (実機の音で確認)。"),
    ]
    for i, n in enumerate(["ビブラート・レイト", "ビブラート・デプス", "カットオフ", "レゾナンス",
                           "アタック・タイム", "ディケイ・タイム", "リリース・タイム", "ビブラート・ディレイ"]):
        new.append(("404X3%X" % i, "404x3%X" % i, "パネル・トーン・モディファイ: " + n, 1, OFFS,
                    "取説に記載なし。本体パネルの Tone Modify。40 1x 3%X / CC / NRPN と同じ働きの 2 段目 (40H = 変化なし)。" % i))
    have = {e["address"] for e in params if e["model"] == "42"}
    for src, addr, label, size, fmt, desc in new:
        if src not in analysis or addr in have:
            continue
        e = p("42", addr, label, size, fmt, desc)
        e["name"] = e["label"] = label
        e["scope"] = "part" if "x" in addr else ("drum" if "m" in addr else "global")
        params.append(e)
    # documented parameters the firmware treats differently from what the manual suggests
    notes = {
        "404x00": "記憶されるだけで音色選択には使われない (実機ファームのエミュレーションで確認)。LSB 0 のマップは 40 4x 01 で決まる。",
        "404x01": "Bank Select LSB 0 のときに使う音色マップ。00H / 05H 以上は無視される。",
        "400133": "Reverb / Chorus / Delay のレベル (40 01 33 / 3A / 58) を全部 0 にしたときだけ出力が完全な無音 (デジタル 0) になる。",
        "40013A": "Reverb / Chorus / Delay のレベルを全部 0 にしたときだけ出力が完全な無音になる。",
        "400158": "Reverb / Chorus / Delay のレベルを全部 0 にしたときだけ出力が完全な無音になる。",
        "400300": "EFX タイプ表にない値は Thru になる。",
    }
    for e in params:
        if e["model"] == "42" and e["address"] in notes:
            e["description"] = (e.get("description", "") + " " + notes[e["address"]]).strip()
    return params


def mt32():
    """MT-32 / CM-32L / CM-64 (LA part), MT-32 owner's manual MIDI implementation."""
    out = []
    patch = [("音色グループ", {"type": "enum", "values": ["A", "B", "Memory", "Rhythm"]}),
             ("音色番号", None), ("キーシフト", {"type": "offset", "center": 24, "unit": "半音"}),
             ("ファイン・チューン", {"type": "offset", "center": 50, "unit": ""}),
             ("ベンド・レンジ", None), ("アサイン・モード", None),
             ("リバーブ・スイッチ", {"type": "bool"}), (None, None), ("出力レベル", None),
             ("パン", {"type": "offset", "center": 7, "unit": ""})]
    for part in range(8):
        for off, (name, fmt) in enumerate(patch):
            if name:
                out.append(p("16", "0300%X%X" % (part, off), "パッチ: " + name, 1, fmt, part=part + 1))
        out.append(p("16", "0300%Xz" % part, "パッチ・テンポラリー", 16, {"type": "hex"}, part=part + 1))
    out.append(p("16", "0301zz", "リズム・セットアップ (テンポラリー)", 4, {"type": "hex"},
                 "キーごと 4 バイト: 音色, 出力レベル, パン, リバーブ"))
    out.append(p("16", "0302zz", "リズム・セットアップ (テンポラリー)", 4, {"type": "hex"}))
    for i, name in enumerate(["マスター・チューン", "リバーブ・モード", "リバーブ・タイム", "リバーブ・レベル"]):
        fmt = {"type": "enum", "values": ["Room", "Hall", "Plate", "Tap Delay"]} if i == 1 else None
        out.append(p("16", "1000%02X" % i, "システム: " + name, 1, fmt))
    for i in range(9):
        out.append(p("16", "1000%02X" % (4 + i), "システム: パーシャル・リザーブ %s" % (i + 1 if i < 8 else "R")))
    for i in range(9):
        out.append(p("16", "1000%02X" % (0x0D + i), "システム: MIDI チャンネル パート %s" % (i + 1 if i < 8 else "R"), 1,
                     {"type": "channel"}))
    out.append(p("16", "100016", "システム: マスター・ボリューム"))
    out += [p("16", "02zzzz", "パッチ・テンポラリー (ベーシック・チャンネル)", 1, {"type": "hex"}),
            p("16", "04zzzz", "音色テンポラリー", 1, {"type": "hex"}),
            p("16", "05zzzz", "パッチ・メモリー", 1, {"type": "hex"}),
            p("16", "08zzzz", "音色メモリー", 1, {"type": "hex"}),
            p("16", "10zzzz", "システム", 1, {"type": "hex"}),
            p("16", "20zzzz", "画面表示", 20, {"type": "ascii"}),
            p("16", "40zzzz", "書き込みリクエスト", 1, {"type": "hex"}),
            p("16", "7Fzzzz", "オール・リセット", 1, {"type": "hex"})]
    return out

def sd90():
    """SD-90 / SD-80 (model 00 48), 4-byte addresses (SD-90 MIDI implementation)."""
    out = []
    # Temporary Patch/Rhythm of part n: 11 00 00 00 + (n-1) * 00 20 00 00; rhythm at +00 10 00 00
    for part in range(32):
        a = 0x11 + part // 4
        n = (part % 4) * 2
        out.append(p("0048", "%02X%Xzzzzz" % (a, n), "パッチ (テンポラリー)", 1, {"type": "hex"}, part=part + 1))
        out.append(p("0048", "%02X%Xzzzzz" % (a, n + 1), "リズム (テンポラリー)", 1, {"type": "hex"}, part=part + 1))
    # Temporary Multitimbre (10 00 00 00)
    out += [p("0048", "100000zz", "マルチティンバー: コモン", 1, {"type": "hex"}),
            p("0048", "100002zz", "マルチティンバー: コーラス", 1, {"type": "hex"}),
            p("0048", "100004zz", "マルチティンバー: リバーブ", 1, {"type": "hex"}),
            p("0048", "100006zz", "マルチティンバー: MFX1", 1, {"type": "hex"}),
            p("0048", "100008zz", "マルチティンバー: MFX2", 1, {"type": "hex"}),
            p("0048", "10000Azz", "マルチティンバー: MFX3", 1, {"type": "hex"})]
    for part in range(32):
        out.append(p("0048", "1000%02Xzz" % (0x20 + part), "マルチティンバー・パート", 1, {"type": "hex"}, part=part + 1))
    for ch in range(16):
        out.append(p("0048", "1000%02Xzz" % (0x40 + ch), "マルチティンバー MIDI Port A ch%d" % (ch + 1), 1, {"type": "hex"}))
        out.append(p("0048", "1000%02Xzz" % (0x50 + ch), "マルチティンバー MIDI Port B ch%d" % (ch + 1), 1, {"type": "hex"}))
    out += [p("0048", "00zzzzzz", "セットアップ", 1, {"type": "hex"}),
            p("0048", "01zzzzzz", "システム", 1, {"type": "hex"}),
            p("0048", "02zzzzzz", "オーディオ", 1, {"type": "hex"}),
            p("0048", "10zzzzzz", "テンポラリー・マルチティンバー", 1, {"type": "hex"})]
    return out

def jv1080():
    """JV-1080 / JV-2080 (model 6A), 4-byte addresses: area level only."""
    return [p("6A", "00zzzzzz", "システム", 1, {"type": "hex"}),
            p("6A", "01zzzzzz", "テンポラリー・パフォーマンス", 1, {"type": "hex"}),
            p("6A", "02zzzzzz", "パフォーマンス・モードのテンポラリー・パッチ", 1, {"type": "hex"}),
            p("6A", "03zzzzzz", "パッチ・モードのテンポラリー・パッチ", 1, {"type": "hex"}),
            p("6A", "10zzzzzz", "ユーザー・パフォーマンス", 1, {"type": "hex"}),
            p("6A", "11zzzzzz", "ユーザー・パッチ", 1, {"type": "hex"})]

# ---- Yamaha XG / MU native (MU1000/MU2000 owner's manual, local/definitions/xg_address_map.txt)

XG_JA = {
    "MASTERTUNE": "マスター・チューン", "MASTERVOLUME": "マスター・ボリューム", "MASTERATTENUATOR": "マスター・アッテネーター",
    "TRANSPOSE": "トランスポーズ", "DRUMSETUPRESET": "ドラム・セットアップ・リセット", "XGSYSTEMON": "XG システム・オン",
    "ALLPARAMETERRESET": "オール・パラメーター・リセット",
    "REVERBTYPEMSB": "リバーブ・タイプ", "CHORUSTYPEMSB": "コーラス・タイプ", "VARIATIONTYPEMSB": "バリエーション・タイプ",
    "REVERBRETURN": "リバーブ・リターン", "CHORUSRETURN": "コーラス・リターン", "VARIATIONRETURN": "バリエーション・リターン",
    "REVERBPAN": "リバーブ・パン", "CHORUSPAN": "コーラス・パン", "VARIATIONPAN": "バリエーション・パン",
    "SENDCHORUSTOREVERB": "コーラス→リバーブ", "SENDVARIATIONTOREVERB": "バリエーション→リバーブ",
    "SENDVARIATIONTOCHORUS": "バリエーション→コーラス", "VARIATIONCONNECTION": "バリエーション接続",
    "VARIATIONPARTNUMBER": "バリエーション・パート", "EQTYPE": "マルチ EQ タイプ",
    "BANKSELECT MSB": "Bank MSB", "BANKSELECT LSB": "Bank LSB", "PROGRAMNUMBER": "プログラム",
    "RcvCHANNEL": "受信チャンネル", "MONO/POLYMODE": "モノ/ポリ", "SAMENOTENUMBER": "同一ノートのキー・アサイン",
    "PARTMODE": "パート・モード", "NOTESHIFT": "ノート・シフト", "DETUNE": "デチューン", "VOLUME": "ボリューム",
    "VELOCITY SENSEDEPTH": "ベロシティ・センス・デプス", "VELOCITY SENSEOFFSET": "ベロシティ・センス・オフセット",
    "PAN": "パン", "NOTELIMITLOW": "ノート・リミット下限", "NOTELIMITHIGH": "ノート・リミット上限",
    "DRYLEVEL": "ドライ・レベル", "CHORUSSEND": "コーラス・センド", "REVERBSEND": "リバーブ・センド",
    "VARIATIONSEND": "バリエーション・センド", "VIBRATORATE": "ビブラート・レイト", "VIBRATODEPTH": "ビブラート・デプス",
    "VIBRATODELAY": "ビブラート・ディレイ", "LOWPASSFILTERCUTOFF FREQUENCY": "カットオフ",
    "LOWPASSFILTER CUTOFF FREQUENCY": "カットオフ", "LOWPASSFILTERRESONANCE": "レゾナンス",
    "EGATTACKTIME": "アタック・タイム", "EGDECAYTIME": "ディケイ・タイム", "EGRELEASETIME": "リリース・タイム",
    "BENDPITCH CONTROL": "ベンド・レンジ", "PORTAMENTOSWITCH": "ポルタメント", "PORTAMENTOTIME": "ポルタメント・タイム",
    "VELOCITYLIMITLOW": "ベロシティ・リミット下限", "VELOCITYLIMITHIGH": "ベロシティ・リミット上限",
    "EQBASSGAIN": "EQ Bass ゲイン", "EQTREBLEGAIN": "EQ Treble ゲイン", "EQBASSFREQUENCY": "EQ Bass 周波数",
    "EQTREBLEFREQUENCY": "EQ Treble 周波数", "HIGHPASSFILTERCUTOFFFREQUENCY": "HPF カットオフ",
    "PITCHCOARSE": "ドラム: ピッチ", "PITCHFINE": "ドラム: ファイン", "LEVEL": "ドラム: レベル",
    "ALTERNATEGROUP": "ドラム: オルタネート・グループ", "KEYASSIGN": "ドラム: キー・アサイン",
    "RcvNOTE OFF": "ドラム: ノートオフ受信", "RcvNOTE ON": "ドラム: ノートオン受信",
    "EGATTACKRATE": "ドラム: アタック", "EGDECAY1RATE": "ドラム: ディケイ 1", "EGDECAY2RATE": "ドラム: ディケイ 2",
    "INPUTGAIN": "A/D 入力ゲイン", "MUTE": "ミュート",
}
XG_WORDS = sorted("""REVERB CHORUS VARIATION INSERTION EFFECT PARAMETER TYPE MSB LSB RETURN SEND TO CONTROL
DEPTH LOW PASS HIGH FILTER CUTOFF FREQUENCY RESONANCE AMPLITUDE PITCH LFO PMOD FMOD AMOD EG ATTACK DECAY
RELEASE TIME RATE LEVEL INITIAL NOTE LIMIT VELOCITY SENSE OFFSET MASTER EQ GAIN BASS TREBLE SHAPE SCALE
TUNING PART MODE NUMBER SWITCH MW BEND CAT PAT AC1 AC2 CONTROLLER PAN LOCK AD SYSTEM ON MESSAGE BULK OUT
INTERVAL PERFORMANCE CHANNEL TRANSPOSE LCD CONTRAST MULTI PORT FOR MIDI DRUM EDIT RCV OUTPUT SELECT VOICE
MAP PLAY UTIL ENTER EXIT VALUE MUTE SOLO AUDITION Q AFTERTOUCH PORTAMENTO VOLUME EXPRESSION HOLD1 SOSTENUTO
SOFTPEDAL MODURATION BANK CHANGE RPN NRPN POLY CH""".split(), key=len, reverse=True)

def xg_label(name):
    if name in XG_JA:
        return XG_JA[name]
    if name.startswith("Rcv"):
        return "受信: " + xg_label(name[3:].upper().replace("(CAT)", "").replace("(PAT)", ""))
    out = []
    for word in name.split(" "):
        i = 0
        while i < len(word):
            for w in XG_WORDS:
                if word.startswith(w, i):
                    out.append(w); i += len(w); break
            else:
                j = i
                while j < len(word) and not any(word.startswith(w, j) for w in XG_WORDS):
                    j += 1
                out.append(word[i:j]); i = j
    return " ".join(out).replace(" MSB", "").title().replace("Eq", "EQ").replace("Lfo", "LFO") \
        .replace("Mw", "MW").replace("Cat ", "CAT ").replace("Pat ", "PAT ").replace("Ac1", "AC1").replace("Ac2", "AC2") \
        .replace("Eg ", "EG ").replace("Rpn", "RPN").replace("Nrpn", "NRPN").replace("Ch ", "CH ").replace("Ad ", "A/D ") \
        .replace("Moduration", "Modulation")

def yamaha(path):
    out = []
    for line in open(path, encoding="utf-8"):
        model, addr, size, rng, name, fmt = line.rstrip("\n").split("|")
        size = int(size, 16)
        e = p(model, addr, xg_label(name), size, json.loads(fmt))
        e["maker"] = "43"
        e["name"] = name
        out.append(e)
    # MSB/LSB pairs of 2-byte types: shown as one value
    return out

def main():
    rows = [l.rstrip("\n").split("|") for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
    params = []
    seen = set()
    for addr, size, rng, name, fmt in rows:
        if addr.startswith("0001"):       # CHANNEL MSG RX PORT, handled by one wildcard entry below
            continue
        if addr in seen:
            continue
        seen.add(addr)
        size = int(size, 16)
        scope = "part" if "x" in addr else ("drum" if "m" in addr else "global")
        p = {"model": "42", "address": addr, "size": size, "name": name, "label": JA.get(name, name),
             "scope": scope, "range": rng, "format": json.loads(fmt)}
        params.append(p)
    params.append({"model": "42", "address": "0001nn", "size": 1, "name": "CHANNELMSGRXPORT",
                   "label": "チャンネル・メッセージ受信ポート", "scope": "global", "range": "00-03",
                    "format": {"type": "enum", "values": ["PORT A", "PORT B", "PORT C", "PORT D"]}})
    params.append({"model": "45", "address": "100000", "size": 32, "name": "DISPLAYLETTERS",
                   "label": "画面表示 (文字)", "scope": "global", "range": "20-7F",
                   "format": {"type": "ascii"}})
    params.append({"model": "45", "address": "100100", "size": 64, "name": "DISPLAYDOTS",
                   "label": "画面表示 (ドット)", "scope": "global", "range": "00-1F",
                   "format": {"type": "hex"}})
    params += gs_extras()
    params = gs_analysis(params)
    params += mt32() + sd90() + jv1080()
    params += yamaha(sys.argv[1].replace("sc8850_address_map.txt", "xg_address_map.txt"))
    universal = [
        {"bytes": "7E 7F 09 01", "label": "GM1 システム・オン", "effect": "gmReset"},
        {"bytes": "7E 7F 09 02", "label": "GM システム・オフ", "effect": "gsReset"},
        {"bytes": "7E 7F 09 03", "label": "GM2 システム・オン", "effect": "gmReset"},
        {"bytes": "7F 7F 04 01", "label": "マスター・ボリューム", "value": "14bit"},
        {"bytes": "7F 7F 04 03", "label": "マスター・ファイン・チューン", "value": "14bit"},
        {"bytes": "7F 7F 04 04", "label": "マスター・コース・チューン", "value": "14bit"},
        {"bytes": "7F 7F 04 05", "label": "グローバル・パラメーター・コントロール"},
        {"bytes": "7E 7F 06 01", "label": "アイデンティティー・リクエスト"},
        {"bytes": "7E ?? 06 01", "label": "アイデンティティー・リクエスト"},
        {"bytes": "7E 7F 08 08", "label": "スケール/オクターブ・チューニング"},
        {"bytes": "7F 7F 0A 01", "label": "キー・ベースド・インスト・コントローラー"},
        {"bytes": "7F 7F 09 01", "label": "チャンネル・プレッシャー・コントロール"},
        {"bytes": "7F 7F 09 03", "label": "コントロール・チェンジ・コントロール"},
        {"bytes": "7F 7F 04 02", "label": "マスター・バランス", "value": "14bit"},
        {"bytes": "7E 7F 06 02", "label": "アイデンティティー・リプライ"},
        {"bytes": "7E 7F 7B 00", "label": "EOF"},
        {"bytes": "7E 7F 7C 00", "label": "Wait"},
        {"bytes": "7E 7F 7D 00", "label": "Cancel"},
        {"bytes": "7E 7F 7E 00", "label": "NAK"},
        {"bytes": "7E 7F 7F 00", "label": "ACK"},
        {"bytes": "7F 7F 06", "label": "MMC コマンド"},
        {"bytes": "7F 7F 01 01", "label": "MTC フル・メッセージ"},
    ]
    doc = {
        "name": "SysEx (GS / XG / MT-32 / SD-90 / JV / Universal)",
        "source": "SC-8850 取扱説明書 MIDI インプリメンテーション (P.232-240) と本プロジェクトのファーム解析 (取説にないパラメーター、挙動の注記), VE-GS Pro / SD-90 / MT-32 MIDI Implementation, MU1000/MU2000 取扱説明書 MIDI データフォーマット",
        "models": MODELS,
        "partBlockToPart": [10, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16],
        "effects": {"40007F": "gsReset", "00007F": "gsReset", "401x15": "rhythmPart", "401x00": "bankProgram"},
        "parameters": params,
        "universal": universal,
    }
    json.dump(doc, open(sys.argv[2], "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"{len(params)} parameters, {len(universal)} universal messages -> {sys.argv[2]}")

main()
