# Build 0117 (= Build 0116 + 歪み系の Drive の倍率、ECHO の大きさ) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build117 --build 117 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。

- 歪み系の Variation (DISTORTION / OVERDRIVE / AMP SIMULATOR) の Drive に種類ごとの倍率 (/128: 3 / 4 / 24、橋渡しの DRV_TAB、sc8850_xgvar.py の DRV_SCALE)。
  8850 の EFX は Drive 2〜13 で MU1000 の Drive 127 の明るさに届いていた (local/analysis/xg_calib/var_drive.py)
- ECHO の Delay Level の倍率 43 → 53
- 実機: 高い倍音の増え方は MU1000 と 0.4〜2.3 dB (DISTORTION 64 は 8850 が 2.3 dB 暗い)。大きさは 8850 が 7〜12 dB 小さいまま
  (MU1000 の SYSTEM つなぎは原音より 9 dB 大きい効果音を足す。8850 の EFX は挿すだけで、Level の上限 127 でも +2〜4 dB)
- エミュの検査 emu_fx_fuzz.py: 問題 0
