#!/usr/bin/env python3
# 純正のプログラムを DIN で流す (sysexio 版、2026-10-21)。配る道具の CoreMIDI の送り方 (1 通を 256 バイトずつのパケットに分ける) では
# キャプチャー基板の出力から書き換えの画面にデータが届かなかった (合言葉の 16 バイトは届いて消去まで進んだ) ので、
# DIN のライブ更新で届いた sysexio (1 通を 1 つのパケット) で流す。合言葉は送らない (本体は消去を終えて "Please play SMF" で待っている前提)。
#   local/venv/bin/python local/analysis/latency_tuning/hw_verify/stock_din_sysexio.py 出力ポート [--unlock]
import os, hashlib, importlib.util, subprocess, sys, time
R = os.path.abspath(__file__).split('/local/')[0]
spec = importlib.util.spec_from_file_location('g5', f'{R}/local/dist/g0005/sc8850_g0005.py')
G = importlib.util.module_from_spec(spec); spec.loader.exec_module(G)
stock = G.read_updater(f'{R}/local/firmware/stock_updater')
assert hashlib.sha256(stock).hexdigest() == G.STOCK_SHA256
port = sys.argv[1]
if '--unlock' in sys.argv:
    subprocess.run([f'{R}/local/bin/sysexio', port, G.UNLOCK.hex(' '), 'listen:0.5'], capture_output=True)
    print('合言葉を送った。消去が終わったら Enter'); input()
blocks = G.din_messages(stock, True)
t0 = time.monotonic()
for k, msgs in enumerate(blocks):
    args = []
    for m in msgs:
        args += [m.hex(), 'wait:75']          # sysexio は 1 通ごとに 50 ms 休む: 合わせて 125 ms
    r = subprocess.run([f'{R}/local/bin/sysexio', port, *args, 'listen:1.0'], capture_output=True, text=True)
    sent = r.stdout.count(' OUT ')
    print(f'ブロック {k:2d}: {sent} / {len(msgs)} 通  {time.monotonic() - t0:5.0f} s', flush=True)
    if sent != len(msgs):
        sys.exit('失敗')
print('成功')
