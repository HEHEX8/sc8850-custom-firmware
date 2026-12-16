# SC-8850 カスタム・ファームウェア Build 0057 (Build 0056 + 4 Tap Delay と OD / DS → Chorus / Flanger / Delay の 6 種)

2026-10-09 に USB で書き込み、実機で確認 (local/hwtest/build57/、解析記録 第 90 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build57 --build 57 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更
- hand21: 4 Tap Delay (プログラム 21) に「状態が負なら +2」(3 Tap Delay と同じ形)
- hand_od_ds: プログラム 27〜32 (OD→Chorus / OD→Flanger / OD→Delay / DS→Chorus / DS→Flanger / DS→Delay)。前半が Distortion と同じセル番号なので、
  Distortion と同じ 4 か所 (入口の直流カット、高域通過、低域通過、ピーキング EQ +4)。置き場所はプログラム 27 と 32 で探し、空きとパラメーターの語の配置と模型の一致を各プログラムで確認

## 確認
- 実機: 7 種 × 刺激 0〜3 の 28 回すべて完全な 0 (修正前の Build 0056 は刺激 1 で OD→Chorus、OD→Flanger、DS→Flanger、4 Tap Delay が残った)
