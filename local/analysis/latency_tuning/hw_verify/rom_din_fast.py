#!/usr/bin/env python3
# 起動 ROM の書き換えの画面へ、合言葉 → 消去の待ち → 像の中身を 1 つの処理で続けて流す (2026-10-21)。
# 配る道具の CoreMIDI の送信 (din_send) を使い、1 通を 1 つのパケットのまま送る (256 バイトずつに分けると、キャプチャー基板の出力から届かなかった)。
#   local/venv/bin/python local/analysis/latency_tuning/hw_verify/rom_din_fast.py program|data 像 出力ポート [消去の待ち 秒]
import os, importlib.util, struct, sys
R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/tools/custom'); sys.path.insert(0, f'{R}/tools')
import toolpath  # noqa
import sc8850_make_updater as MU
spec = importlib.util.spec_from_file_location('g5', f'{R}/local/dist/g0005/sc8850_g0005.py')
G = importlib.util.module_from_spec(spec); spec.loader.exec_module(G)
dev, path, port = sys.argv[1], sys.argv[2], sys.argv[3]
wait = float(sys.argv[4]) if len(sys.argv) > 4 else 25
img = open(path, 'rb').read()
base = MU.BASES[dev]


def send_one(self, msg):                       # 1 通を 1 つのパケットで
    buf = bytearray(struct.pack('<I', 1)) + struct.pack('<QH', 0, len(msg)) + msg
    while len(buf) % 4:
        buf += b'\0'
    raw = self.c.create_string_buffer(bytes(buf), len(buf))
    if self.cm.MIDISend(self.out_port, self.dest, raw):
        raise SystemExit('送れない')


G.CoreMidi.send = send_one
G.SIZE, G.BASE = len(img), base                # din_messages は G.SIZE / G.BASE で番地を作る
assert G.message(base, img[:224]) == MU.message(base, img[:224])
G.din_send(img, port, True, erase_wait=wait)
print('\n成功')
