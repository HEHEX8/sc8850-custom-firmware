# SC-8850 カスタム・ファームウェア Build 0050 (Build 0049 + Distortion・OD1/OD2 の入口側の修正、途中)

2026-10-08 に USB で書き込み (実機で一部確認、解析記録 第 90 回)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build50 --build 50 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (tools/custom/lsp_blockfix.py の hand4 / hand42)
- Distortion (プログラム 4): 入口の直流カット + その後ろの高域通過 (ring[11]) と低域通過 (ring[13]) に sign_fix (3 つ)
- OD1/OD2 (プログラム 42): R の直流カット・高域通過・低域通過、L の直流カット・高域通過 2 段・低域通過に sign_fix (7 つ)

## 確認
- エミュ (刺激 0〜3): 入口側のセルはすべて 0 になる。ただし歪みの後ろのループ (0.0196 の積分器 2 段と遅延つきの帰還) が、刺激によって揺れ続ける
  (Distortion は 12 通り中 5 通りで残る)。実機も刺激によって残る / 残らない (local/hwtest/build50/r/)
- 未完: 後段のループの直し方は調査中
