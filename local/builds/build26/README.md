# SC-8850 カスタム・ファームウェア Build 0026 (Build 0025 + XG → GS ブリッジ + XG 維持の中継の修正)

**実機では未試験**。版 113C / Build 0026 / 10/07/2026 18:19:27。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方 (日時は作った時刻が入る。同じ像を作り直すときだけ `--when 2026-10-07T18:19:27`): `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build26 --build 26 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (解析記録 第 67 回)
- **VERSION 画面のビルド番号を 10 進で表示** (tools/custom/sc8850_dcfix_patch.py): 画面は番号を 16 進の数字で出すので、画面用の番号取得を自前の関数 (0x2a1260、16 ビットの BCD を返す) に向けた。0000〜9999 が 10 進で出る。エミュで確認: Build 0023 は「Build 0017 / 10/05/2026 / 23:15:00」(実機と同じ)、Build 0026 は「Build 0026 / 10/07/2026 / 18:19:27」
- **XG → GS ブリッジ** (tools/custom/sc8850_xgbridge.py、フラッシュ 0x2d8000〜0x2d8af0、RAM 0x1010800〜): ファームウェアが無視する XG パラメーターを GS の DT1 に翻訳してパネルの仮想 MIDI 入力に投げる。
  Variation / Insertion Effect 1 → EFX (タイプ表 + パラメーター写像)、ディレイ系の Variation → System Delay、Chorus / Reverb / Multi EQ の各パラメーター、パートとドラムの Variation Send → Delay Send か EFX スイッチ
- **XG 維持の中継の修正** (tools/custom/sc8850_xgkeep.py): 中継した Roland メッセージのあと XG ディスパッチャーが古い表項目で ROM の先頭をバイト・ループに掛けていたのを、種類 4 (ループなし) の項目に差し替えて止める
- Build 0025 の #31〜#33 の修正はそのまま (ブリッジが #31 の読み飛ばしを自分のものに差し替える)

Build 0025 との像の差: XG のプール語 7 か所 + 表 0x2019ac〜 (ブリッジの stepper へ)、0x21d84a (RTS → JMP)、0x21dd1a〜 (20 B)、0x21ef5a〜 (12 B)、0x21e018 / 0x20d4a0 (XG On の初期化)、
xgkeep の stub 0x2b5000〜 / 0x2b50c0、ブリッジ 0x2d8000〜、版文字列、ビルド番号、末尾の日時

## エミュレーターでの確認 (2026-10-07)
- tools/bughunt/sc8850_xg_check.py --fix --bridge --wrap: 9 / 9 (第 66 回の不具合の修正は保たれる)
- ブリッジの単体試験 (local/README の外、解析記録 第 67 回): 単発・バルク・XG ヘッダー相当の連発で例外 0、GS 側の値は期待どおり
- tools/custom/sc8850_build_check.py (基準 Build 0025、6 曲: RX_PORT / EFX_ORDER / CHORUS_FB / XG_KEEP / HOCKET64 / XG_BULK): XP への書き込み 32408 / 32408 同じ順・同じ値、音量差 0、CPU 例外 0
- アップデーター: 復号して像と完全一致 (md5 6546ede3…)

## 実機で見ること
1. Build 0026 を書き込み、Build 0023〜0025 と同じに動くこと (USB ポート 6 本、音、ビットマップ、XG 維持とモード表示)
2. 実機検証キュー 15 (local/hwtest/SC8850_XG_BRIDGE.mid): 5 つの区間でそれぞれ効果が付くこと。純正や 0025 では付かない
3. 実機検証キュー 14 (SC8850_XG_*.mid) は 0025 と同じ結果になること (WRAP は最後に鳴る)
4. 手持ちの XG の曲 (Variation / Insertion を使うもの) で、効果の種類と掛かり方が極端におかしくないか
