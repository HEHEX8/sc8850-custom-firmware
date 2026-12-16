# Build 0129 (= Build 0128 + XG モードの CC72 の換算) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build129 --build 129 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- XG モードの CC72 (Release Time) を折れ線で換算してから純正の処理へ (CC の表 0x20056c → sc8850_xgvar.py の cc72、表 0x2d9da0)。
  MU1000 は 64〜88 で余韻がほとんど変わらず 96 から伸びる、8850 は 64 を超えるとすぐ伸びた (Strings 88 で MU1000 0.21 / 8850 1.21 秒、96 で 0.41 / 1.78)
- 実機: Strings 88 で 0.21 / 0.23 秒、96 で 0.41 / 0.39。Piano 96 で 0.49 / 0.42。Saw Lead の 80〜96 は 8850 が短め (0.09〜0.28 / 0.03〜0.10)
- 確かめて直さなかったもの: CC73 (Attack) は 2 台でほぼ同じ。強さの効き方は 63 音色の中央値で 0.7 dB 以内。パンは振り切りだけ違う
  (MU1000 は反対側 −39 dB、8850 は −19.7 dB で止まる)
- エミュの検査 emu_fx_fuzz.py: 問題 0
