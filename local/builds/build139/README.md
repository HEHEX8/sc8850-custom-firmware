# Build 0139 (= Build 0138 + 30 曲の測り直しでもう 1 回詰めた CC7 の倍率) — 2026-10-23 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build139 --build 139 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- 0138 で測った 30 曲 (results/corpus_b0138) で閉ループ: 111 音色、|差| 中央 0.60 dB、27 音色を直した
- エミュの検査 emu_fx_fuzz.py: 問題 0
