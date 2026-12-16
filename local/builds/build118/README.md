# Build 0118 (= Build 0117 + 種類を選んだときに EFX へ既定の値) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build118 --build 118 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。橋渡しの呼び口 EFX_HOOK、sc8850_xgvar.py の EFX_PRESETS。

- Reverb 系の Variation (HALL1 / ROOM1 / STAGE1 / PLATE): EFX の Time を MU1000 の既定の RT60 になる値に (純正 + 橋渡しは 4 種類とも 2.79 秒)。
  実機: HALL1 1.63 / 1.63 秒、STAGE1 1.79 / 1.79、PLATE 2.06 / 1.98、ROOM1 0.48 / 1.07 (8850 の EFX の Reverb はこれより短くできない)
- 歪み系: EFX の Level を 127
- 確かめたこと: 純正の GS の道では、EFX の型の 20 ms あとに送ったパラメーターも捨てられない (local/analysis/xg_calib/efx_switch_drop.py)
- エミュの検査 emu_fx_fuzz.py: 問題 0
