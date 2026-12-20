#!/usr/bin/env python3
"""ROM の解析から、アプリ向けの SC-8850 の音源の定義を作る。

  tools/rom/make_module_definition.py [out]

local/definitions/sc8850_maps_all.json と sc8850_kits_all.json (本体のデータ ROM から読み解き、ファームのエミュで確かめたもの) を
読み、SC-8850.module を書く: 4 つのマップ (LSB 1-4) の全音色、隠れた XG の並びのマップ (LSB 119)、GM2 のバンク
(MSB 121 / LSB 122)、鳴るキー付きのドラムキット、ユーザー音色とユーザー・ドラムセットの工場出荷の中身、
ファームが従う選び方の決まり (ない音色やキットへのプログラム・チェンジは無視、LSB 0 はパートのマップを選ぶ、
ドラムパートでは MSB を無視 ...)。

出力は本体の ROM から取ったデータなので、この機械の中だけに置き (既定: アプリの音色のフォルダー)、倉庫には入れない。
"""
import json
import os
import sys

ROOT = os.path.join(os.path.dirname(__file__), "..", "..")
DEFS = os.path.join(ROOT, "local", "definitions")
OUT = os.path.expanduser("~/Library/Application Support/I2SCapture/Instruments/SC-8850.module")


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else OUT
    maps = json.load(open(os.path.join(DEFS, "sc8850_maps_all.json")))
    kits = json.load(open(os.path.join(DEFS, "sc8850_kits_all.json")))
    extra = maps["extra"]

    tones = []          # [lsb (マップ), msb, プログラム 1-128, 名前]
    for m, entries in maps["maps"].items():
        for t in entries:
            tones.append([int(m), t["msb"], t["program"], t["name"]])
    for t in extra["hiddenMapLsb119"]["tones"]:
        tones.append([119, t["msb"], t["program"], t["name"]])

    def keys(k):
        return {str(x["key"]): x["name"] for x in k["keys"]}

    drum_kits = []      # [lsb (マップ), プログラム 1-128, 名前, {キー: 名前}]
    for m, entries in kits["kits"].items():
        for k in entries:
            drum_kits.append([int(m), k["program"], k["name"], keys(k)])
    for k in extra["hiddenMapLsb119"]["kits"]:
        drum_kits.append([119, k["program"], k["name"], keys(k)])
    # ユーザー・ドラムセット 65 / 66 (マップ 2-4): 工場出荷の中身は ROM のキット (SC-88 STANDARD 1、
    # SC-55 STANDARD)
    by = {(m, p): (n, ks) for m, p, n, ks in drum_kits}
    factory = {65: by[(2, 1)], 66: by[(1, 1)]}
    for m, sets in extra["userDrumSets"].items():
        for s in sets:
            name, ks = factory[s["program"]]
            drum_kits.append([int(m), s["program"], s["default_name"], ks])

    gm2 = [[t["lsb"], t["program"], t["name"]] for t in extra["gm2"]]           # [バリエーション, プログラム, 名前]
    gm2_kits = [[k["program"], k["name"], keys(k)] for k in extra["gm2Kits"]]
    user = {msb: [[u["program"], u["default_name"]] for u in extra["userInstruments"][f"msb{msb}"]] for msb in (64, 65)}

    definition = {
        "format": "i2scapture-module",
        "version": 1,
        "name": "Roland SC-8850",
        "source": "SC-8850 data ROM R01561945 (tone maps, kits, display names), selection rules observed on the "
                  "firmware emulation (control program R01678145); built by tools/rom/make_module_definition.py",
        "rules": {
            "maps": [1, 2, 3, 4, 119],          # マップを選ぶ LSB の値
            "partMapDefault": 4,                # LSB 0: パートのマップ (40 4x 01)、電源投入時は SC-8850 のマップ
            "gm2Lsb": 122,                      # LSB 122: GM2 のマップ、MSB = バリエーション
            "gm2Msb": 121,                      # MSB 121: GM2 の音色、LSB = バリエーション (どのマップでも)。ドラムパートをメロディーにする
            "gm2DrumMsb": 120,                  # MSB 120: これらのプログラムの GM2 のキット (パートをドラムパートにする)
            "gm2DrumPrograms": [1, 9, 17, 25, 26, 33, 41, 49, 57],
            "userInstrumentMsbs": [64, 65],     # ユーザー音色: マップ 2-4 (マップ 1 では無視)
            "missing": "ignore",                # 何もない所へのプログラム・チェンジ: パートは音色を保つ
            "drumIgnoresMsb": True,
            # 隠れた XG モード (エミュ、sc8850-dev:/root/domino_work/maps の xgtest/xgmap/xgparam): XG System On
            # (43 1n 4C 00 00 7E 00) で、ファームは LSB 119 のマップの上で XG のバンクの決まりに切り替わる。GS リセットか
            # GM / GM2 System On まで続く。XG のパラメーターの SysEx (パート・モード 08 pp 07、バンク / プログラム 08 pp 01-03) はその間だけ効く。
            # MSB 127: キット = プログラム (プログラム 121-128: 標準のキット、キットのないほかのものは無視)。MSB 126: SFX のキット
            # (プログラム 1-2 = キット 121-122)、プログラム 9 から上はプログラム - 8 の GM2 のキット (9 = GM2 STANDARD ... 65 = GM2 SFX。
            # 全プログラムを番兵のキットで探った、xg126.py)、ほかは無視。MSB 64: SFX の音色
            # (バリエーション 125、LSB は無視)。ほかの MSB: LSB = バリエーション (ないものは無視、LSB 101 から上はバリエーション 0。
            # 表にはバリエーション 101 の項目と、125 としての SFX の音色があるが、その LSB ではバリエーション 0 が鳴る。SFX の音色は
            # MSB 64 からだけ)。
            # パート 10 は標準のキット、ほかはバリエーション 0 で始まる。パート 10 で MSB 0 にするとメロディーになる。
            # LSB 64 / 65: ユーザー音色 (MSB 64 / 65)。XG にそのバリエーションがあるプログラムだけ
            # (エミュの xg6465.py: 全プログラムを、前に番兵の音色を置いて試した。プログラム 81 は xg81.py で別の番兵で確かめ直した。
            # 名前 = ユーザー音色の中身)
            "xg": {"map": 119, "drumMsb": 127, "sfxKitMsb": 126, "sfxKitBase": 120, "sfxToneMsb": 64,
                   "sfxVariation": 125, "variationFallbackFrom": 101, "kitFallbackFrom": 121, "sfxKitGM2Offset": 8,
                   "userVariations": {"64": [5, 8, 11, 13, 17, 19, 20, 24, 28, 32, 34, 39, 40, 50, 51, 53, 54, 55, 56, 60, 63, 64, 67, 76, 81, 83, 84, 85, 86, 88, 89, 90, 91, 92, 93, 94, 96, 97, 98, 99, 100, 101, 102, 103, 104, 109, 112, 118, 119, 120], "65": [8, 17, 19, 20, 32, 34, 39, 50, 51, 53, 56, 81, 83, 85, 88, 90, 91, 92, 93, 94, 96, 97, 98, 99, 100, 102, 103, 104, 118, 119]}},
        },
        "tones": tones,
        "kits": drum_kits,
        "gm2": gm2,
        "gm2Kits": gm2_kits,
        "userInstruments": {str(k): v for k, v in user.items()},
    }
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w") as f:
        json.dump(definition, f, ensure_ascii=False, separators=(",", ":"))
    print(f"{out}: 音色 {len(tones)}、キット {len(drum_kits)}、GM2 の音色 {len(gm2)}、GM2 のキット {len(gm2_kits)}")


if __name__ == "__main__":
    main()
