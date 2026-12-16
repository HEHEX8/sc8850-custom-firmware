# SC-8850 カスタム・ファームウェア Build 0055 (Build 0054 + 3 Tap Delay の修正)

2026-10-09 に USB で書き込み、実機で確認 (local/hwtest/build55/、解析記録 第 90 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build55 --build 55 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (hand20)
- 3 Tap Delay (プログラム 20): Gate Reverb と同じ形 (入口の直流カットが ERAM に直接書く、遅延の帰還を入口で足す)。「状態が負なら +2」

## 確認
- エミュ: 刺激 12 通りすべてで出力が完全な 0 (修正前は 6 通りで残り)。内部では ERAM の −16 (切り捨て) が回り続ける
- 実機: 刺激 12 通りすべて完全な 0 (修正前の Build 0054 は 11 通り中 3 通りで残り)
