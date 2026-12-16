# SC-8850 カスタム・ファームウェア Build 0032 (Build 0031 + 不具合 #37 の対策: リバーブのリミット・サイクルを無音時に閉じる)

**2026-10-08 未明に書き込み、#37 / #19 / #29 を実機で確認** (local/hwtest/build32/)。版 113C / Build 0032 / 10/08/2026 00:09:06。起動画像は local/firmware/splash/splash_user2.png (2 秒)。
作り方 (同じ像を作り直すときだけ `--when 2026-10-08T00:09:06`): `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build32 --build 32 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
md5 d03f8adb7f663094104ce04f1a5d4e0a (アップデーターを復号して像と一致)。Build 0030 (#29) と 0031 (#19) の分を含む

## 変更 (解析記録 第 72 回、tools/custom/sc8850_bugfix2.py #37)
- **無音にならない件 (#37)**: 実機ではシステム・リバーブの帰還ループが、音が通ったあと最下位ビットのリミット・サイクルに落ちることがある (±4 LSB、−126 dBFS、左右無相関、広帯域。
  XG_BRIDGE / Hisoutensoku の後で 4 回に 3 回、純正でも)。耳には聞こえないが出力が完全な 0 にならず、録音の無音判定が終わらない。
  Reverb Level 0 で即座に 0、GS リセット・All Sound Off・Time / Character / Macro の変更では消えない (かえって起こすこともある)。エミュでは再現しない
- 対策: 50 Hz のエフェクト処理のコーラス処理の呼び出し (リテラル 0x26feb0) をゲートに通す。全ボイスが空いた状態 (RAM 0x10004ac = 128) が 12 秒続いたら
  リバーブの出口 (XP チップ 1 の IRAM3 目標 60、書き込み 0x2725ca) を 0 に、無音のあいだ 64 回ごとに閉じ直し、ボイスが鳴った最初の回にパラメーター (0x10542c9 × 4) から戻す。
  パラメーターも画面も変えない。12 秒は Reverb Time 127 (RT60 6.6 秒) の余韻が −110 dB になる時間

Build 0031 との像の差: 0x26feb0 (50 Hz の呼び出し)、stub 0x2da1c0〜、ビルド番号、末尾の日時

## エミュレーターでの確認 (2026-10-08)
- ゲートの RAM: 5 秒で約 250 回、600 回 (12 秒) で閉じ、64 回ごとに閉じ直し、音で開く。16 秒あけた 2 音目のリバーブの余韻は 1 音目と同じ (−74.46 dB)
- tools/custom/sc8850_build_check.py (基準 Build 0031、9 曲、REVERB_TIME を含む): 書き込み 32408 / 32408 同じ、例外 0、音の差 0.09 dB 以下。XG の追加機能 ALL OK、DIN 起動・Hisoutensoku 全曲で例外 0

## 実機で見ること
1. Build 0032 を書き込み、XG_BRIDGE と Hisoutensoku の切り出しを 3 回ずつ流して、曲の 12 秒後から完全な 0 になること (こちらで ffmpeg + smfplay で録る)
2. 0031 の分: SC8850_PEQ_FREQ.mid の 315 Hz の山が 316 Hz 前後。0030 の分: M.Tune / U.INST の [DEC]+[INC] 送信
