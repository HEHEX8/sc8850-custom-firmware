# SC-8850 カスタム・ファームウェア Build 0033 (Build 0032 + USB でのフラッシュ書き換え)

**2026-10-08 未明に `updater_skipff/` (DIN、約 9 分) で書き込み、USB での書き換えを実機で確認**。版 113C / Build 0033 / 10/08/2026 00:42:15。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方 (同じ像を作り直すときだけ `--when 2026-10-08T00:42:15`): `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build33 --build 33 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (解析記録 第 73 回、tools/custom/sc8850_usbflash.py)
- **USB でのフラッシュ書き換え**: 表示用 SysEx (モデル 45) の番地 30 cc 00 で、本体 USB から新しい像の違う部分だけを送って書き換える。
  ブロック (64 KB) 単位で、変わるブロックだけを消去して書き込み、照合し、全ブロックを再保護してからウォッチドッグで再起動する。
  こちら側の道具は tools/firmware/sc8850_usbflash_send.py (`send 新しい像.bin`)。Build 0032 → 0033 程度の差なら数秒で書き換わる見込み
- ビットマップ改造のディスパッチに 30 xx xx の分岐を追加 (21 / 22 の描画はエミュで 0032 と同じ画面)
- アップデーターは 2 種類: `updater/` (純正と同じ形、約 10 分) と `updater_skipff/` (0xFF だけの通を抜いた形、3918 通、アプリでは約 9 分。2026-10-08 に実機で書き込み済み)

Build 0032 との像の差: 0x2d2000〜 (ビットマップ改造の stub)、0x2dc000〜 (書き換え、1200 B)、ビルド番号、末尾の日時

## エミュレーターでの確認 (2026-10-08)
- 書き換え (Build 0031 + 書き換え → Build 0032 + 書き換え): 語単位の差分 5 件 184 B / 4 KB ページ丸ごと 95 件 20 KB の両方で、フラッシュが新しい像と完全一致、
  再起動後に演奏画面、再起動後のハッシュ 256 ページ一致。ブロックをまたぐ STORE (エラー 2) と STORE の抜け (エラー 0x10) では書き込まず元のまま
- tools/custom/sc8850_build_check.py (基準 Build 0032、3 曲): 書き込み 32408 / 32408 同じ、例外 0、音の差 0 dB
- エミュの USB サブ MCU の模型を、ゲートアレイ 0x3a のビット 0 (サブ MCU のリセット) で初期化するように直した (local/xptrace/submcu_reset.patch)。
  直す前は、ウォッチドッグのリセット後の起動がサブ MCU へのプログラム転送 (0x27607a) で止まっていた。実機では内蔵 ROM が起動のたびに 0x3a = 00 を書くので同じ問題は起きない見込み

## 実機での結果 (2026-10-08 未明)
- `updater_skipff/` (3918 通) で書き込み完了、`sc8850_usbflash_send.py hash` で全 256 ページが Build 0033 と一致 (= 0xFF を抜いた形で正しく書ける、HASH の返事が届く)
- USB での書き換え: 0033 を日時だけ変えて作り直した像 (ブロック 0x2 / 0xf、語の差分 2 件 16 B) を送る → 本体が自分で再起動し全ページ一致、
  元の 0033 へ戻す (ページ丸ごと 38 件 8 KB でも試した) も全ページ一致。受け入れ 1.7 秒、全体 10.1 秒 (再起動の待ちを詰めた後)。ウォッチドッグの再起動は実機でも正常

## 実機で見ること (準備時)
1. Build 0033 を DIN のアップデーターで書き込む (`updater_skipff/` を試すなら約 8 分。途中で止まったら `updater/` で入れ直す)
2. 背面スイッチ USB で `local/venv/bin/python tools/firmware/sc8850_usbflash_send.py hash` → "on the module: local/builds/build33/..." と出ること (返事が 256 ページ分届く)
3. 次のビルドができたら `sc8850_usbflash_send.py send 新しい像.bin`。COMMIT のあと本体が自分で再起動し、ハッシュが全ページ一致すること。
   再起動しない (ロゴのまま) ときは電源を入れ直して `hash` で中身を確認、起動しなければ DIN のアップデーターで戻す
