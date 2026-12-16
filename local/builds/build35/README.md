# SC-8850 カスタム・ファームウェア Build 0035 (Build 0034 + #37 の根本修正、出口を閉じる対策は外した)

**2026-10-08 に USB で書き込み、実機で #37 の根本修正を確認** (local/hwtest/build35/)。版 113C / Build 0035 / 10/08/2026 06:24:28。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方 (同じ像を作り直すときだけ `--when 2026-10-08T06:24:28`): `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build35 --build 35 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (解析記録 第 78 回)
- **#37 の根本修正** (tools/custom/sc8850_dcfix_patch.py の xp1_input_nudge): リバーブ (XP チップ 1) の入口の直流カットの状態 i3[05] にも、
  コーラス / ディレイの入口と同じ nudge (毎サンプル 0 の方へ 1) を入れた。6 命令の連続した空きが無いので、先頭の 0〜3 (proc[3e] / proc[3f] を mix[08] / mix[09] へ写す) を 1〜4 にずらし、
  0 番 (入出力の io6 は残す) に格納、251〜255 に残りを置いた。累算器は 250 番から次のサンプルの 1 番まで使われず、その間に掛け算は無い
- **#37 の出口を閉じる対策 (Build 0032〜0034) を外した** (tools/custom/sc8850_bugfix2.py の REVERB_GATE = False。コードはフラッシュに残るが呼ばれない)

## エミュレーターでの確認
- Hall 2 + Reverb Time 127 の和音: 余韻は修正前と同じ値で減衰し 13.7 秒で完全な 0 (修正前は 78 % / rms 2.4 の揺れが続く)。XG_BRIDGE: 曲の間は同じ、34.3 秒で完全な 0
- build_check (Build 0029 / 0029 + 修正、4 曲; Build 0034 / 0035、2 曲): XP への書き込み同一、音の差 0.05 dB 以下

## 実機での結果 (2026-10-08)
- Hall 2 + Time 127 の和音: 14.92 秒から完全な 0 が 30 秒続く (Build 0034 では 79 % / rms 2.6 の揺れ)
- XG_BRIDGE 3 回: 35.10 / 35.13 / 35.21 秒から完全な 0 が 35〜40 秒続く。Hisoutensoku の切り出し: 14.94 秒から完全な 0 が 35 秒続く
