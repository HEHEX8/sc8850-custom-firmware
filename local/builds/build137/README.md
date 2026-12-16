# Build 0137 (= Build 0136 + XG のドラムのアタック・ディケイの向き) — 2026-10-23 作成

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build137 --build 137 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- XG のドラムの設定 3n rr 0D / 0E / 0F (EG Attack / Decay 1 / Decay 2) を TVA の時間に足す処理 (sc8850_xgextra.py、第 69 回) の向きを直した。
  XG の値は速さ (大きいほど時間が短い) なのに 64 との差をそのまま時間に足していた。SysEx でも、0135 から訳す NRPN 16 / 17 でも直る
  (0136 は NRPN の訳のほうで 128 − 値 にしていた。それを外して SysEx を受ける側で直した)
- エミュ: NRPN / SysEx とも、アタック 0 で山 6 → 162 ms、ディケイ 127 で減衰 284 → 24 ms (96 ms、Decay 1 だけのとき)。emu_fx_fuzz.py 問題 0
