# SC-8850 カスタム・ファームウェア Build 0060 (Build 0057 + GTR Multi 3 の遅延の帰還の直流)

2026-10-09 に USB で書き込み、実機で確認 (local/hwtest/build60/、解析記録 第 91 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build60 --build 60 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更
- hand55 (GTR Multi 3、プログラム 55) に 2 か所: コーラスの前の直流カット (状態 ring[09]、0x103 で保存) と、遅延の帰還の中の直流カット
  (状態 ring[0b]、0x165 で保存) に「状態が負なら +2」。保存の後に空きがないので、次のパスの最初の読み (0x0f9 / 0x15c) の前に ring[0a] / ring[0c] で直す
  (lsp_signfix.py ORACLE=09,09 / 0b,0b)。配置: `0a,0a,A,0f,13,17,1a,16;0c,0c,B,23,27,35,38,34`
- Build 0059 (2 つ目の状態変数フィルター ring[3e] / ring[40] の補正) は実機で 12 中 9 が残り、効果なしとして外した

## 確認
- 実機: GTR Multi 3 × 刺激 0〜11 で 12 中 11 が完全な 0、残った刺激 7 は録り直しで完全な 0 (Build 0057 は 12 中 7 が残り)。残ったときの形は同じ 160 ms 周期
- エミュ: 12 / 12 が完全な 0。止まった状態の ERAM は遅延 −2・コーラス −1 の一定値 (Build 0057 は −16 / −17 の混ざった模様)
