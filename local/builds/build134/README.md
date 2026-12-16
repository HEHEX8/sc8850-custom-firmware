# Build 0134 (= Build 0133 + 外からの GS の SysEx で XG を抜けない、XG の表示メッセージ、曲のパートで詰めた CC7 の倍率) — 2026-10-22 実機に入れた

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build134 --build 134 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
解析記録 第 112 回。データ ROM d0003 と組む。

- **外からの Roland の SysEx で XG を抜けない** (sc8850_xgkeep.py): XG モード中に MIDI の口から届いた GS / 表示の DT1・RQ1 は、XG のまま GS の処理へ渡す。
  XG を抜けるのは明示的なリセット (GS リセット 40 00 7F、システム・モード 00 00 7F) だけ。それまでは純正どおり、どの DT1 / RQ1 でも GS リセットがかかり、そのメッセージは捨てられた
  (ユーザー「明示的なリセットを送ってないのにリセットがかかるのは意図しない動作」)
- **XG の表示メッセージ** (sc8850_xgdisp.py、0x2da800〜、RAM 0x1012000〜): Display Letter (06 00 00〜1F) を題名欄の文字 (GS 45 10 00 00) に、
  Display Bitmap (07 00 00〜2F、16×16、1 B に 7 画素) を 16×16 の絵 (GS 45 10 01 00、1 B に 5 画素) に組み直して、パネルの仮の入力へ。一部の画素だけの更新もできる
- **CC7 の倍率を曲のパートで詰めた** (local/analysis/xg_hw/song_part_fit.py): BAN2 / DANCE / 千本桜のパートを 1 つずつ 2 台で鳴らした差から 17 音色
- 実機: XG で音量 50 → 外から GS の DT1 で 30 にして −8.85 dB (計算 −8.87)、GS リセットで 100 に戻る。曲の波高率 (MU1000 / 0133 / 0134) DANCE 4.9 / 3.8 / 4.6、
  BAN2 3.1 / 4.3 / 3.9、千本桜 2.4 / 2.9 / 2.4
- エミュ: XG の文字・絵・一部の更新が液晶に出る、XG のまま。emu_fx_fuzz.py 問題 0
