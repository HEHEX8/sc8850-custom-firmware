# SC-8850 カスタム・ファームウェア Build 0056 (Build 0055 + Reverb の修正)

2026-10-09 に USB で書き込み、実機で確認 (local/hwtest/build56/、解析記録 第 90 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build56 --build 56 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (hand25)
- Reverb (プログラム 25): Gate Reverb と同じ形の入口の直流カット (状態 ring[07]) に「状態が負なら +2」

## 確認
- エミュ: 刺激 12 通りすべてで出力が完全な 0 (修正前は 8 通りで残り)
- 実機: 刺激 12 通りすべて完全な 0 (修正前の Build 0055 は 12 通り中 7 通りで、まばらな粒 (最大 102) が残った)。
  Mod Delay は修正前から実機 12 / 12 が 0 なので触らない。Stereo Delay は修正すると内部が動き続けるようになるので見送り
