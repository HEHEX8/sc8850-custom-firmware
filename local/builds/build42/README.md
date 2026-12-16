# SC-8850 カスタム・ファームウェア Build 0042 (Build 0041 + Clean Gt Multi 2 の直流カット修正)

**2026-10-08 に USB で書き込み、実機で確認** (local/hwtest/build42/)。版 113C / Build 0042。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build42 --build 42 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (解析記録 第 87 回)
- Clean Gt Multi 2 (EFX 04 04、LSP プログラム 57) の入口の直流カット (状態 ring[07] → [06]、y = ring[1c]) を手作りで修正 (tools/custom/lsp_blockfix.py の hand57)。
  パスの最後に、保存済みの y と状態から「y < 0 なら状態 + 2」を書き戻す (空き語 0x169 と末尾 0x16b-0x16f、パラメーターの語は動かさない)

## 確認
- エミュ: 刺激 4 通りすべて 2.2〜2.5 秒で完全な 0 (修正前 rms 14〜19)。65 種 × 4 通りで 232 → 236 / 260 回 (ほかの種類は変化なし)。鳴っている間の差 −65 dB
- 実機: 2 回とも 2.1〜2.2 秒で完全な 0 (Build 0041 は rms 14.3 の揺れが続く、local/hwtest/build41/efx_0404_1.wav)
