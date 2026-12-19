#!/usr/bin/env python3
"""ほぼ純正の SC-8850 プログラム ROM を組む (S 系列、2026-12-19)。純正の動きを実機で確かめるための像。

純正のプログラム ROM (paths.ROMS/sc8850_program.bin) に、次の 4 つだけを当てる。ほかの改造 (DC の直し・速くする改造・不具合の直し・XG・
起動画面・液晶まわり・ALL の仕様変更・吸い出し) は何も入れない。
  1. 版の表示 (tools/custom/sc8850_dcfix_patch.py の marking): VERSION 画面に版 113B と S の番号、組み立ての時刻。
     サブ MCU へ渡す版の番号 0x0113 は純正のまま (表示の呼び先だけ替える)
  2. USB の標準化 (tools/custom/sc8850_usbmidi.py): サブ MCU の記述子だけ。クラス準拠の USB-MIDI、VID:PID は開発版・汎用版と同じ Roland の 0582:0003
  3. 表示の SysEx の入口 (tools/custom/sc8850_bitmapfx.py の汎用版の形): 番地 30 xx xx を USB の書き換えへ渡すだけ (ビットマップの追加は入れない)
  4. USB の書き換え (tools/custom/sc8850_usbflash.py の汎用版の形): BEGIN / STORE / STATUS / HASH / COMMIT の 5 命令だけ。書き終えたら表示して止まる
     (電源を入れ直す)。送り手は tools/firmware/sc8850_usbflash_send.py
返事は純正の関数 (MIDI の解析 0x258b50、出力の列 2 の 0x25a846) を直に呼び、純正の道 (SCRX → 列 5 → USB0 のタスク) で USB の Part A へ出る。

    local/venv/bin/python tools/custom/sc8850_build_stockusb.py OUT_DIR --build 1
        → OUT_DIR/R01678145_stockusb_sNNNN.bin、updater/ と updater_skipff/ (起動 ROM の DIN の更新用 MIDI)
"""
import argparse
import datetime
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import paths  # noqa: E402
import sc8850_dcfix_patch as DC  # noqa: E402
import sc8850_usbmidi as UM  # noqa: E402
import sc8850_bitmapfx as BX  # noqa: E402
import sc8850_usbflash as UFL  # noqa: E402

BASE = 0x200000
VERSION = 0x113B                 # VERSION 画面の版 (113C = 開発版、113A = 汎用版、113B = ほぼ純正)
TOOLS = os.path.dirname(os.path.abspath(__file__))


def fix_checksum(img):
    """起動 ROM の更新が確かめる和: 最後の 16 ビット語 = それより前の語の和"""
    n = len(img) // 2
    s = sum(int.from_bytes(img[2 * i:2 * i + 2], 'big') for i in range(n - 1)) & 0xffff
    img[-2:] = s.to_bytes(2, 'big')


def patches(stock, number, when):
    """(ROM の中の位置, バイト列) の一覧。重なりがないことを確かめる"""
    out = [(a - BASE, d) for a, d in DC.marking(VERSION, number, when)]
    out += UM.image_patches(stock, vid=UM.GENERIC_VID_PID[0], pid=UM.GENERIC_VID_PID[1])
    out += BX.image_patches(stock, generic=True)
    out += UFL.image_patches(stock, generic=True)
    spans = sorted((o, o + len(d)) for o, d in out)
    for (s0, e0), (s1, e1) in zip(spans, spans[1:]):
        assert e0 <= s1, f'重なり: {s0 + BASE:#x}-{e0 + BASE:#x} と {s1 + BASE:#x}-{e1 + BASE:#x}'
    return out


def build(out_dir, number, when):
    stock = open(os.path.join(paths.ROMS, 'sc8850_program.bin'), 'rb').read()
    img = bytearray(stock)
    for o, d in patches(stock, number, when):
        img[o:o + len(d)] = d
    fix_checksum(img)
    assert UFL.present(bytes(img)), 'USB の書き換えが像に入っていない'
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f'R01678145_stockusb_s{number:04d}.bin')
    open(path, 'wb').write(img)
    for sub, extra in (('updater', []), ('updater_skipff', ['--skip-ff'])):
        subprocess.run([sys.executable, os.path.join(TOOLS, 'sc8850_make_updater.py'), path, os.path.join(out_dir, sub),
                        '--device', 'program'] + extra, check=True, capture_output=True)
    return path, stock, bytes(img)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--build', type=int, required=True)
    ap.add_argument('--when', help='古い像を作り直すときだけ (YYYY-MM-DDTHH:MM:SS)。既定は今の時刻')
    a = ap.parse_args()
    when = datetime.datetime.fromisoformat(a.when) if a.when else datetime.datetime.now().replace(microsecond=0)
    path, stock, img = build(a.out, a.build, when)
    diff = sum(1 for x, y in zip(stock, img) if x != y)
    print(f'{path}: 純正と {diff} バイト違う')
