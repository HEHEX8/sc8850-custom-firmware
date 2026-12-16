# Build 0131 (= Build 0130 + Flanger 系の大きさ) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build131 --build 131 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- 0130 の測定 (results/cho_types_b0130_sc.json) で Chorus の大きさの倍率を閉ループで直した。FLANGER1〜3 は 25 / 31 / 35 → 18 / 25 / 16
- 実機: FLANGER1〜3 は −8.73 / −6.50 / −4.79 dB (目標 −8.61 / −6.65 / −5.49)
- エミュの検査 emu_fx_fuzz.py: 問題 0
