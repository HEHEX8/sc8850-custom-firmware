# SC-8850 カスタム・ファームウェア Build 0040 (Build 0039 + Rhodes Multi の直流カット修正 + LSP の読み出しコマンド)

**2026-10-08 に USB で書き込み、実機で確認** (local/hwtest/build40/final/)。版 113C / Build 0040。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build40 --build 40 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (解析記録 第 85 回)
- Rhodes Multi (EFX 04 06、LSP プログラム 60) の最後の直流カット (オート・パンの手前、左右) を手作りで修正 (tools/custom/lsp_blockfix.py の hand60、
  sc8850_dcfix_patch.py の LSP_HAND)。末尾の出力コピー (0x162-0x168) を 2 つの保存に畳んで空けた 0x163-0x16f に「y < 0 なら状態 + 2 を保存し直す」を左右に置く
- 実機の LSP の規則に合わせた並び: 条件ジャンプの遅延スロットは 1 つ、ジャンプの語は A を書き換える (A = src × 行き先バイト)
- USB 書き込み器にコマンド 30 0C (LSP のホスト空間 0x000-0x1ff をホスト・ポート経由で DRAM に写す、ペイロード付きなら番地 0 を 512 回)。
  読み出しは tools/firmware/sc8850_lspdump.py

## 確認
- エミュ (新しい LSP の規則): Rhodes Multi は刺激 4 通りすべて 2.4〜2.7 秒で完全な 0。65 種 × 4 通りで 231 / 260 回が完全な 0 (Build 0039 は 227、差は Rhodes Multi だけ)。
  鳴っている間の差は −63 dB (取れた直流の分)
- 実機: Rhodes Multi が 2 回とも 2.1 秒で完全な 0 (Build 0039 は rms 6.5〜8.0 の揺れが続く、local/hwtest/build39/efx_0406_*.wav)
- 途中の版 (local/hwtest/build40/first/、variants/、period/、lspdump/) は、エミュの規則の誤り (遅延スロット 2 つ、ジャンプの語は A を変えない) のまま並べたもの。解析記録 第 85 回
