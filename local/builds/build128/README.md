# Build 0128 (= Build 0127 + XG モードの CC7 に音色ごとの倍率) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build128 --build 128 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。tools/custom/sc8850_xgvol.py (0x2b3100〜、表 local/definitions/xg_cc7_scale.json、作り方 local/analysis/xg_calib/part_scale_fit.py)。

- データ ROM の写し (空きのレコード 232 件) で直しきれなかった XG の音色の大きさを、XG モードの CC7 で補う: CC の表 0x200468 を stub へ。
  パートの +0x415 = 119 (XG の通常の音色の表) のとき、+0x39c = XG の LSB、+0x39d = PC で表を引き、値 x 倍率 / 128 を +0x435 / +0x3a4 へ (127 で止める)。GS モードは純正
- 248 音色 (残りのずれ 1.5 dB 以上、立ち上がりの遅い音色は外す)。エミュ: 大きさの釣り合いのずれ 中央 1.04 → 0.41 dB、6 dB を超える音色 40 → 5 (d0001 は 2.59 dB・101)
- 実機: Ovrdrive −0.6、MuteStlG −0.4、CleanGtr −0.4、Bass&Ld −0.2、GrandPno +0.2、Trumpet −1.1 dB (d0001 では +5.4 / +14.4 / −5.3 / −3.4 / −3.8 / −1.1)
- 弱点: CC7 のあとで音色だけを替えたパートは、次の CC7 まで前の音色の倍率のまま。XG の SysEx のパートの Volume (08 nn 0B) には掛からない
- エミュの検査 emu_fx_fuzz.py: 問題 0
