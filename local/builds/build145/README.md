# Build 0145 (= Build 0144 + 0144 で測り直した 100 曲でもう 1 回詰めた CC7 の倍率) — 2026-10-23 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build145 --build 145 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- 0144 で XG の SMF 100 曲をパートごとに測り直した (results/corpus_b0144、ドラムの鍵ごとの設定を直したあと): 643 パートで MU1000 とのずれ |差| 中央 0136 1.74 → 0144 1.00 dB、
  平均 2.56 → 1.84、4 dB 以上 143 → 81。その結果で 24 音色の倍率を直した (193 音色、|差| 中央 0.60 dB)
- 実機の 3 曲の区間 (MU1000 / 0144 / 0145 の波高率): DANCE 4.9 / 4.6 / 4.7、BAN2 3.0 / 4.0 / 4.2、千本桜 2.5 / 2.5 / 2.5
- エミュの検査 emu_fx_fuzz.py: 問題 0
