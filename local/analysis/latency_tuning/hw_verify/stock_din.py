#!/usr/bin/env python3
# 純正 (2000/11/28) のプログラムを DIN で本体へ流す (2026-10-21)。配る道具 (local/dist/g0005/sc8850_g0005.py) の DIN の送信をそのまま使い、
# 像だけ純正にする。本体は [F2][EDIT][EXIT][MUTE] を押したまま電源を入れた書き換えの画面、背面スイッチ MIDI、MIDI IN 2 につながる出力から。
#   local/venv/bin/python local/analysis/latency_tuning/hw_verify/stock_din.py 出力ポート (番号か名前の一部) [消去の待ち 秒 (既定 60)]
# (実機では消去が 60 秒より早く終わる: 2026-10-21 ユーザー)
import hashlib, importlib.util, os, sys
R = os.path.abspath(__file__).split('/local/')[0]
spec = importlib.util.spec_from_file_location('g5', f'{R}/local/dist/g0005/sc8850_g0005.py')
G = importlib.util.module_from_spec(spec); spec.loader.exec_module(G)
stock = G.read_updater(f'{R}/local/firmware/stock_updater')
assert hashlib.sha256(stock).hexdigest() == G.STOCK_SHA256, '純正の像が違う'
assert stock == open(f'{R}/local/rom/stock/sc8850_program.bin', 'rb').read(), '手元の純正の ROM と違う'
G.din_send(stock, sys.argv[1], skip_ff=True, erase_wait=float(sys.argv[2]) if len(sys.argv) > 2 else G.ERASE_WAIT)
print('\n成功')
