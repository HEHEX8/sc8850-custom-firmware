# SC-8850 カスタム・ファームウェア Build 0061 (Build 0060 + 3D Delay)

2026-10-09 に USB で書き込み、実機で確認 (local/hwtest/build61/、解析記録 第 91 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build61 --build 61 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更
- hand49 (3D Delay、プログラム 49) を HAND / LSP_HAND に戻した。入口の直流カット (状態 ring[05]、0x019 で保存) に「**y (ring[07]) が負なら状態 +1**」
  (第 90 回の Build 0058 は「状態が負なら +2」で実機の効果なし)。配置は同じ語 `07,05,A,ad,b1,b5,b8,b4,1`

## 確認
- 実機: 3D Delay × 刺激 0〜11 で 12 中 11 が完全な 0。刺激 9 は録り直しでも残るが、rms 0.12・最大 4 LSB・0.9 % の標本だけのまばらな粒 (約 −126 dBFS)
  (Build 0057 は 12 中 2〜3 で残り)
- エミュ: 12 / 12 が完全な 0 (Build 0060 は 12 中 4 が残り)。鳴っている間の修正前との差 −73 dB (GTR Multi 3 の Build 0060 は −69 dB)
