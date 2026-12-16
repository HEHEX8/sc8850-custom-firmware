# SC-8850 カスタム・ファームウェア Build 0039 (Build 0038 + Tremolo / Auto Pan の直流カット修正)

**2026-10-08 に USB で書き込み、実機で確認** (local/hwtest/build39/)。版 113C / Build 0039。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build39 --build 39 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (解析記録 第 84 回)
- EFX (LSP) の直流カット修正を作る道具 (tools/custom/lsp_blockfix.py) の欠陥を直した: 左右 2 つの直流カットが同じ入口の語を選ぶと、後のジャンプが前を上書きして片方の修正が呼ばれなかった。
  入口の重なりを避け、同じ入口のものは 1 つのブロックにまとめる (block3m)
- 修正を残すプログラムに Tremolo (52)・Auto Pan (53) を追加 (LSP_KEEP = 9, 13, 39, 52, 53)

## 確認
- エミュ: Tremolo・Auto Pan は刺激 4 通りすべてで 2.1〜2.6 秒で完全な 0 (Build 0038 では rms 6.5〜11.7 の揺れ)。65 種 × 4 通りで 227 / 260 回が完全な 0。
  直した道具で 40 本すべてを修正しても 227 回 (新たに効くプログラムなし)。build_check (Build 0038 比、3 曲) 差 0 dB
- 実機: Tremolo・Auto Pan とも 2 回ずつ 2.2 秒で完全な 0 (Build 0038 の Tremolo は rms 10.7 の揺れ)
