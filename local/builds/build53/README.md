# SC-8850 カスタム・ファームウェア Build 0053 (Build 0052 + GTR Multi 3 の歪みの段の修正、途中)

2026-10-09 に USB で書き込み、実機で一部確認 (local/hwtest/build53/、解析記録 第 90 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build53 --build 53 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (hand55)
- GTR Multi 3 (プログラム 55) の歪みの段 (Distortion と同じ並び): 入口の直流カット (状態 ring[07]、y ring[41])、高域通過 ring[42]、
  低域通過 ring[44]、音色のフィルター t1 ring[47] に sign_fix。音色のフィルター t2 (ring[49]) は空きが足りず置けていない

## 確認
- 実機: 刺激 0 は 2 回とも完全な 0 (Build 0052 では 2 回とも rms 57)、刺激 2 も 0。刺激 1 と 3 は rms 約 57 で残る
- エミュ: 12 通りすべて出力 0 (修正前も 0)。エミュでは実機の残りが再現しない
