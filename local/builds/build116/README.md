# Build 0116 (= Build 0115 + XG の Variation の Delay 系を MU1000 に合わせる) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build116 --build 116 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。tools/custom/sc8850_xgvar.py (0x2dfe00〜) と橋渡しの呼び口 DLY_HOOK / DLY_LEVEL、Chorus の改造の XGON_NEXT。

- Delay 系 (DELAY L,C,R / DELAY L,R / ECHO / CROSS DELAY) を選ぶと、GS の Delay に種類ごとの中央の時間・左右の比・3 つの大きさ・Feedback を入れる
  (純正 + 橋渡しは 4 種類とも GS の既定の 340 ms のまま)。Delay Level = Return x 種類の倍率 / 64。XG On のあとは DELAY L,C,R
- 実機: こだまの時刻は MU1000 と同じ形 (DELAY L,C,R 左 330 / 右 170 / 中央 500 ms)、尾の大きさの差 0.0〜0.5 dB (ECHO だけ 1.8 dB 小さい → 次の版で倍率 43 → 53)
- エミュの検査 emu_fx_fuzz.py: 問題 0
