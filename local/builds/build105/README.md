# Build 0105 (= Build 0104 + XG の音色・キットの選び方を MU に近く) — 実機未試験

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build105 --build 105 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
ユーザーの指示 (2026-10-21): 「XG モードで msb 64 / 65 をユーザー音色に回さず、MSB 126 のキットも通るようにプログラム側も直して」

**データ ROM の XG 版 xg2 (local/builds/xgdata/sc8850_data_xg2.bin) と組む版。** プログラムだけでも動くが、純正のデータ ROM では XG の LSB 64 / 65 が Roland の 80 音色だけ、MSB 126 は SFX の 2 キットだけになる。

## 0104 からの違い (tools/custom/sc8850_xgbank.py、解析記録 第 106 回)

| 所 | 純正 | 0105 |
|---|---|---|
| 0x20a2a8 (音色の項目を求める 0x20a29a の頭) | msb 64 / 65 ならユーザー音色の道 | パートの LSB の欄が 119 (XG の表) なら通常の道。XG の LSB 64 / 65 (Other Waves) が表から鳴る |
| 0x21e4fc (SysEx 08 nn 01 = 64) | LSB の欄に 125 を書き、ユーザー音色の道へ | CC と同じく SFX (msb 125、LSB の欄 119) |
| CC の MSB 126 (#10 の stub 0x2b6520) | PC + 120 (#10 の修正で PC 8 以上は無視) | MU の 8 キットを表で行の番号に (PC 1・2 SFX、17〜19 Techno、33 Sakura、34 Small Latin、35 China)、ほかは無視 |
| SysEx の MSB 126 (0x21e4c6) | PC + 119 (1 ずれ、範囲の検査なし = #10 の残り) | CC と同じ表 (stub 0x2db814) |

違うバイトは 0x20a2a8 (16)、0x21e4c6 (22)、0x21e4fd (5)、0x2b6520 (32)、0x2db800 (60 + 表 35) と版の日時・検査和だけ。SHA-256 2435ed52…

## エミュ (tools/bughunt/sc8850_xgdata_check.py --xgbank、xg2 と組んで)

- 音色: CC は LSB 0〜127 × PC 1〜128 の 16,384 通りすべてデータ ROM の表どおり (LSB 64 / 65 を含む)。SysEx も表どおり (予想しない 256 は LSB 126 / 127 の行: 表が無く、データ ROM でも埋めない行)
- SFX (MSB 64): CC と SysEx とも 128 番すべて SFX の行どおり (純正の SysEx はユーザー音色だった)
- MSB 126: CC と SysEx とも 128 番すべて表どおり。範囲の外のパラメーター 0 (0104 + xg1 は SysEx で 119 番が範囲の外 = #10 の残り)
- GS のユーザー音色 (GS リセット後 MSB 64 / 65 × LSB 0〜4) は 0104 と同じ

## 実機で確かめること

1. 書き込んで起動する (USB の速い書き換え、0104 からの差分)
2. データ ROM を xg2 にする (DIN、[F3][EDIT][EXIT][MUTE]、local/builds/xgdata/updater_skipff_xg2)。先に純正の像から戻し用のアップデーターを作っておく
3. XG の曲で LSB 64 / 65 の音色、MSB 126 PC 17 (Techno) が鳴る、GS の曲は変わらない
