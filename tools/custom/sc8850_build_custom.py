#!/usr/bin/env python3
"""Builds a custom SC-8850 program image: the DC fix (tools/custom/sc8850_dcfix_patch.py image --no-routine: the XP0 / XP1
DC cuts; the EFX program fixes only with --lsp, as in Builds 0004 / 0005, which broke Lo-Fi 1 on the hardware) plus every SH modification of tools/custom/sc8850_mods.py, with the updater checksum fixed, and the MIDI
updater for it.

    local/venv/bin/python tools/custom/sc8850_build_custom.py OUT_DIR --build 6 [--no-mods]   (the image carries the time it was built; --when only to reproduce an old image)
        [--splash IMAGE.png|.pbm [--splash-invert]] [--splash-ms 1000]

--generic: 汎用版 (Build 系列とは別の G 系列)。専用の SysEx を送らないと働かない実装 (8850SEQ のメーター出力、解析用の診断コマンド、
液晶ビットマップの差分表示、ALL の機種の上限の外からの切り替え 30 11) を抜き (2026-12-16 からの方針。ALL モードの仕様変更・ROM の吸い出し・
USB の書き換えは入れる)、起動画面は改造 ROM であることの絵 (既定 local/firmware/splash/splash_generic.pbm) にし、
版表示は 113A、像は R01678145_generic_gNNNN.bin (例: local/builds/generic/g0001 --build 1 --generic)。

ROM の吸い出しの命令 30 10 (tools/custom/sc8850_romdump.py) は Build 系列・G 系列の両方にいつも入る (2026-10-19 から)。
開発版はすべて Build 系列に載せる (経緯のアーカイブ)。以前の R 系列 (R0001〜R0003、113D) は local/builds/romdump/ に残すだけ。

OUT_DIR gets R01678145_custom_bNNNN.bin, updater/ (erase.mid, p0000-p0015.mid) and updater_skipff/ (the same without the
all-FF messages, about 8 minutes instead of 10).
"""
import argparse
import datetime
import os
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_mods as MODS  # noqa: E402
import sc8850_splash as SP  # noqa: E402

TOOLS = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable


def fix_checksum(img):
    img = bytearray(img)
    n = len(img) // 2
    s = sum(struct.unpack(f'>{n - 1}H', img[:-2])) & 0xffff
    img[-2:] = struct.pack('>H', s)
    return img


def build(out, number, when, mods=True, splash=None, splash_ms=SP.SHOW_MS, lsp=False, diag=False, generic=False, romdump=True):
    os.makedirs(out, exist_ok=True)
    tmp = tempfile.mkdtemp()
    base = os.path.join(tmp, 'dcfix.bin')
    subprocess.run([PY, os.path.join(TOOLS, 'sc8850_dcfix_patch.py'), 'image', base] + (['--lsp'] if lsp else []) + ['--no-routine',
                    '--version', '113A' if generic else '113C', '--build', str(number), '--when', when], check=True, capture_output=True)
    img = open(base, 'rb').read()
    if mods:
        img = MODS.apply(img, splash, splash_ms, generic, romdump)
    if diag:
        import sc8850_bootdiag as BD
        img = BD.apply(bytes(img))
    img = fix_checksum(img)
    name = 'generic_g' if generic else 'custom_b'
    path = os.path.join(out, f'R01678145_{name}{number:04d}.bin')
    open(path, 'wb').write(img)
    subprocess.run([PY, os.path.join(TOOLS, 'sc8850_make_updater.py'), path, os.path.join(out, 'updater'), '--device', 'program'],
                   check=True, capture_output=True)
    subprocess.run([PY, os.path.join(TOOLS, 'sc8850_make_updater.py'), path, os.path.join(out, 'updater_skipff'), '--device', 'program',
                    '--skip-ff'], check=True, capture_output=True)
    return path


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--build', type=int, required=True)
    ap.add_argument('--when', help='only to reproduce an existing image bit for bit; leave it out so the VERSION screen shows the real build time')
    ap.add_argument('--no-mods', action='store_true')
    ap.add_argument('--splash', help='start-up image (default: the text placeholder)')
    ap.add_argument('--splash-invert', action='store_true')
    ap.add_argument('--splash-ms', type=int, default=SP.SHOW_MS)
    ap.add_argument('--diag', action='store_true', help='boot-time stamps on the play screen (tools/custom/sc8850_bootdiag.py)')
    ap.add_argument('--lsp', action='store_true', help='also the EFX (LSP) program DC fixes (Build 0004/0005; broke Lo-Fi 1 on the hardware)')
    ap.add_argument('--generic', action='store_true', help='汎用版 (G 系列): 専用ソフト向けの実装を抜く、版表示 113A')
    ap.add_argument('--no-romdump', action='store_true', help='吸い出しの命令 30 10 を入れない (既定は入れる)')
    a = ap.parse_args()
    assert not (a.generic and a.diag), '--diag は汎用版には入れない'   # 起動画面は 2026-12-16 から汎用版にも (--splash local/firmware/splash/splash_generic.pbm)
    a.when = a.when or datetime.datetime.now().replace(microsecond=0).isoformat()
    print('build time', a.when.replace('T', ' '))
    if a.generic and not a.splash:            # 汎用版の起動画面の既定: 改造 ROM であること・作った人・Claude 入り (local/firmware/splash/make_generic_splash.swift)
        a.splash = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'local', 'firmware', 'splash', 'splash_generic.pbm')
    sp = SP.load(a.splash, a.splash_invert) if a.splash else None
    print(build(a.out, a.build, a.when, not a.no_mods, sp, a.splash_ms, a.lsp, a.diag, a.generic, not a.no_romdump))
