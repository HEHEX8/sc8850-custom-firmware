# SC-8850 カスタム・ファームウェア Build 0052 (Build 0051 + OD1/OD2 のピーキング EQ の補正)

2026-10-08 に USB で書き込み、実機で確認 (local/hwtest/build52/、解析記録 第 90 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build52 --build 52 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (hand42)
- L (OD1) と R (OD2) のピーキング EQ の状態 ring[25] / ring[50] に sign_fix k = 4

## 確認
- エミュ: 刺激 12 通りすべてで出力が完全な 0。内部には状態変数フィルター 2 の小さな揺れ (±4〜9、直流の上) が残る
- 実機: OD1/OD2 を刺激 12 通り、すべて完全な 0 (電源の入れ直しで版を確認した後。音の入っていなかった 6 本は取り直し)
