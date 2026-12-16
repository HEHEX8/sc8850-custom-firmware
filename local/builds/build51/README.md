# SC-8850 カスタム・ファームウェア Build 0051 (Build 0050 + Distortion のピーキング EQ の補正)

2026-10-08 に USB で書き込み、実機で確認 (local/hwtest/build51/、解析記録 第 90 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build51 --build 51 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (hand4)
- 歪みの後ろの 97 Hz のピーキング EQ (極の半径 0.9964) の状態 ring[25] に sign_fix k = 4 (負なら +4)。
  floor の片寄りで直流 −1 万前後に止まり、刺激によってはそこで約 97 Hz の揺れ (リミット・サイクル) が続いていた

## 確認
- エミュ: 刺激 12 通りすべてで出力が完全な 0 (修正前は 5 通りで残り)。内部には ±100 程度の小さな揺れが残る (状態変数フィルター 2)
- 実機: Distortion を刺激 12 通り、すべて完全な 0
