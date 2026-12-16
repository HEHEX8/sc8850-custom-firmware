# Build 0127 (= Build 0126 + CC74 の換算を 0.85 倍に) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build127 --build 127 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。

- 0125 / 0126 の CC74 の換算 (64 より下を 0.6 倍) は、9:50〜11:15 の MU1000 の測定 (SD-90 の AFX の Center Canceler がかかっていた) から作っていた。
  MU1000 だけ測り直した値 (local/analysis/xg_calib/mu_redo.py) で、Saw Lead は純正の受け方が MU1000 に近く、Piano は閉じすぎ → 0.85 倍。
  実機: Saw Lead の CC74 32 で 高い倍音 MU1000 −23 / 8850 −22 dB、48 で −10 / −8。Piano は 32 で −17 / −23 (純正は −25)
- CC71 (64 との差を半分) は測り直した値でも合っている (Saw Lead 96 で +5 / +4、Piano 96 で +4 / +5)
- エミュの検査 emu_fx_fuzz.py: 問題 0
