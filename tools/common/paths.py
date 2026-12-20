"""道具が使う、機械ごとに違う置き場を 1 か所にまとめる。

どれも環境変数 (SC8850_<NAME>) から取り、なければ local/paths.json
({"roms": "...", "emu_cli": "..."}) から、それもなければ下の macOS の既定を使う。Linux では
データの横に local/paths.json を置く (例 {"roms": "/root/SC8850_Analysis/local/roms"})。
"""
import json
import os

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
_CONFIG = os.path.join(ROOT, 'local', 'paths.json')
_cfg = json.load(open(_CONFIG)) if os.path.exists(_CONFIG) else {}


def get(name, default):
    return os.environ.get('SC8850_' + name.upper()) or _cfg.get(name) or default


# SC-8850 の ROM (sc8850_boot / data / program / wave / wave_chip1・2.bin、役割の名前。部品番号との対応は docs/ROM地図.md)。
# 2026-10-19 からプロジェクトの中に持つ (88emuPlayer の置き場は 88emuPlayer 用)。中身は local/rom/stock/README.md
ROMS = get('roms', os.path.join(ROOT, 'local', 'rom', 'stock'))
# The Usual Suspects' 88EmuCli (tools/firmware/emu_probe.py)。2026-10-23 に ~/Downloads から local/emu88player へ移した
EMU_CLI = get('emu_cli', os.path.join(ROOT, 'local', 'emu88player', '88EmuCli'))
# 試験に使う曲 (SMF) と元の音源。外 (~/Downloads、~/Desktop、NAS) から 2026-10-23 に写した。中身は local/songs/README.md
SONGS = get('songs', os.path.join(ROOT, 'local', 'songs'))
