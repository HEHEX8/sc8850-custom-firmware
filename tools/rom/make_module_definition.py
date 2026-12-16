#!/usr/bin/env python3
"""Builds the app's sound module definition of the SC-8850 from the ROM analysis.

  tools/rom/make_module_definition.py [out]

Reads local/definitions/sc8850_maps_all.json and sc8850_kits_all.json (decoded from the
module's data ROM and checked on the firmware emulation) and writes SC-8850.module: every tone
of the four maps (LSB 1-4), the hidden XG-layout map (LSB 119), the GM2 bank (MSB 121 / LSB 122),
the drum kits with their sounding keys, the user instruments' and user drum sets' factory
contents, and the selection rules the firmware follows (a program change to a tone or kit that
does not exist is ignored; LSB 0 selects the part's map; MSB is ignored on a drum part ...).

The output is data from the module's ROM: it stays on this machine (default: the app's
instruments folder) and is not part of the repository.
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

    tones = []          # [lsb (map), msb, program 1-128, name]
    for m, entries in maps["maps"].items():
        for t in entries:
            tones.append([int(m), t["msb"], t["program"], t["name"]])
    for t in extra["hiddenMapLsb119"]["tones"]:
        tones.append([119, t["msb"], t["program"], t["name"]])

    def keys(k):
        return {str(x["key"]): x["name"] for x in k["keys"]}

    drum_kits = []      # [lsb (map), program 1-128, name, {key: name}]
    for m, entries in kits["kits"].items():
        for k in entries:
            drum_kits.append([int(m), k["program"], k["name"], keys(k)])
    for k in extra["hiddenMapLsb119"]["kits"]:
        drum_kits.append([119, k["program"], k["name"], keys(k)])
    # user drum sets 65 / 66 (maps 2-4): their factory contents are ROM kits (SC-88 STANDARD 1,
    # SC-55 STANDARD)
    by = {(m, p): (n, ks) for m, p, n, ks in drum_kits}
    factory = {65: by[(2, 1)], 66: by[(1, 1)]}
    for m, sets in extra["userDrumSets"].items():
        for s in sets:
            name, ks = factory[s["program"]]
            drum_kits.append([int(m), s["program"], s["default_name"], ks])

    gm2 = [[t["lsb"], t["program"], t["name"]] for t in extra["gm2"]]           # [variation, program, name]
    gm2_kits = [[k["program"], k["name"], keys(k)] for k in extra["gm2Kits"]]
    user = {msb: [[u["program"], u["default_name"]] for u in extra["userInstruments"][f"msb{msb}"]] for msb in (64, 65)}

    definition = {
        "format": "i2scapture-module",
        "version": 1,
        "name": "Roland SC-8850",
        "source": "SC-8850 data ROM R01561945 (tone maps, kits, display names), selection rules observed on the "
                  "firmware emulation (control program R01678145); built by tools/rom/make_module_definition.py",
        "rules": {
            "maps": [1, 2, 3, 4, 119],          # LSB values that select a map
            "partMapDefault": 4,                # LSB 0: the part's map (40 4x 01), SC-8850 map at power-on
            "gm2Lsb": 122,                      # LSB 122: GM2 map, MSB = variation
            "gm2Msb": 121,                      # MSB 121: GM2 tone, LSB = variation (any map); makes a drum part melodic
            "gm2DrumMsb": 120,                  # MSB 120: GM2 kit with these programs (makes the part a drum part)
            "gm2DrumPrograms": [1, 9, 17, 25, 26, 33, 41, 49, 57],
            "userInstrumentMsbs": [64, 65],     # user instruments: maps 2-4 (map 1: ignored)
            "missing": "ignore",                # a program change to nothing: the part keeps its tone
            "drumIgnoresMsb": True,
            # hidden XG mode (emulator, xgtest/xgmap/xgparam in sc8850-dev:/root/domino_work/maps): XG System On
            # (43 1n 4C 00 00 7E 00) switches the firmware to XG bank rules over the LSB 119 map, until a GS reset or
            # GM / GM2 System On; XG parameter SysEx (part mode 08 pp 07, bank / program 08 pp 01-03) work only then.
            # MSB 127: kit = program (programs 121-128: standard kit, others without a kit ignored); MSB 126: SFX kits
            # (program 1-2 = kits 121-122), programs 9 and up the GM2 kit of program - 8 (9 = GM2 STANDARD ... 65 = GM2 SFX;
            # every program probed with a sentinel kit, xg126.py), others ignored; MSB 64: the SFX tones
            # (variation 125, LSB ignored); any other MSB: LSB = variation (missing: ignored, LSB 101 and up: variation 0 -
            # the table has variation-101 entries and the SFX tones as 125, but those LSBs play variation 0; the SFX tones
            # only through MSB 64).
            # Part 10 starts as the standard kit, the others as variation 0; MSB 0 on part 10 makes it melodic.
            # LSB 64 / 65: the user instruments (MSB 64 / 65), only for the programs XG has those variations for
            # (emulator xg6465.py: every program with a sentinel tone before it, program 81 rechecked with another sentinel
            # in xg81.py; names = the user instruments' contents)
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
    print(f"{out}: {len(tones)} tones, {len(drum_kits)} kits, {len(gm2)} GM2 tones, {len(gm2_kits)} GM2 kits")


if __name__ == "__main__":
    main()
