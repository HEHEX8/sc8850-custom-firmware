# Build 0119 (= Build 0118 + Tremolo / Auto Pan の既定) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build119 --build 119 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。sc8850_xgvar.py の EFX_PRESETS に Tremolo / Auto Pan (EFX の Rate / Depth)。

- 実機: Tremolo 4.88 / 4.66 Hz・揺れ 1.4 / 1.45 dB、Auto Pan 3.71 / 3.69 Hz・2.0 / 1.88 dB (MU1000 / 8850)。純正 + 橋渡しは 3.05 Hz・5.8 dB
- 曲が送る P1 / P2 は橋渡しのまま値を写す (P1 は MU1000 の 0.042 Hz / 段、EFX は 0.051 Hz / 段で近い。P2 は 8850 が約 2 倍深い)。表引きは未
- エミュの検査 emu_fx_fuzz.py: 問題 0
