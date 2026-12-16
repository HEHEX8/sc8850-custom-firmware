# SC-8850 カスタム・ファームウェア Build 0043 (Build 0042 + OD/Rotary・PH/Rotary・Rotary Multi の直流カット修正)

**2026-10-08 に USB で書き込み、実機で確認** (local/hwtest/build43/、A/ が試験した同じ中身)。版 113C / Build 0043。
作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build43 --build 43 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (解析記録 第 87 回)
- tools/custom/lsp_blockfix.py の手作り修正 (LSP_HAND = 43, 57, 60, 62, 63):
  - OD / Rotary (11 04、プログラム 43): R の入口の直流カット (状態 ring[05]、y/2 ring[0d])。待ち合わせの空き語 0x15f / 0x162 と末尾で
  - PH / Rotary (11 07、プログラム 63): 入口の直流カット (状態 ring[10]、y/2 ring[16])。末尾で
  - Rotary Multi (03 00、プログラム 62): ロータリー部の直流カット (状態 ring[07]、y ring[20])。末尾 (tail_fix) で

## 確認
- エミュ: 3 種とも刺激 4 通りで 2.2〜3.0 秒で完全な 0。65 種 × 4 通りで 247 / 260 回が完全な 0 (Build 0042 は 236)。鳴っている間の差 −66〜−70 dB
- 実機: Rotary Multi は 2 回とも 2.0 秒で完全な 0。OD / Rotary は rms 31〜44 → 2 回中 1 回が 2.5 秒で完全な 0、もう 1 回は R に rms 3.8 の小さな残り。
  PH / Rotary は R に rms 4.0 の小さな残り (修正前からある形)。残りは約 220 サンプルごとの段が続いては止まる形で、エミュには出ない (ロータリー部の短い遅延の中を回る値、未解決)
