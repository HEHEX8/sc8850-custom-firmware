# 汎用版 (G 系列) の改造ファームウェア

Build 系列 (local/builds/buildNN、版表示 113C) とは別の系列。**専用ソフト向けの実装を抜いて、どのシーケンサー・どの使い方でも効く改造だけ**を入れる。
フォルダーは `gNNNN/`、像は `R01678145_generic_gNNNN.bin`、VERSION 画面は **Version 113A** + Build NNNN (+ 作った日時)。

作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/generic/gNNNN --build N --generic --lsp` (`--splash` は付けられない)
(`--generic` は tools/custom/sc8850_mods.py の `patches(..., generic=True)` と tools/custom/sc8850_usbflash.py の `image_patches(..., generic=True)`)

## 方針 (2026-12-16、ユーザー。2026-12-19 に改めた)
2026-12-19 (G0008 から): 液晶ビットマップの表示 (専用の SysEx だが、SC-8850 Bitmap などで誰でも送れる) と、開発版の速さの改良・F1 + F4 で液晶を止める・書き換えの画面も入れる。
抜くのはメーター出力・解析の命令・開発機の配線が前提のものだけ。

専用の SysEx を送らないと働かないものは抜く。ALL モードの仕様変更 (機種の上限と規格の表示の反転) は入れる (外からの切り替え 30 11 は抜く)。
ROM の吸い出しと USB の書き換えは入れる。起動画面は入れるが、改造 ROM であること・作った人・Claude 入りを示す絵にする (local/firmware/splash/splash_generic.pbm)。

## 抜いたもの
| 何 | モジュール | 理由 |
|---|---|---|
| パートのレベル・メーターと入力の詰まりの回数 (30 0E / 30 0F、MAIN の刻み・USB の待ち・警告のフック) | sc8850_meterout.py | 8850SEQ の依頼 (第 93 回) |
| BENCH (30 05)、DIAG (30 06、起動時の USB サブ MCU 転送の計時フック)、診断リセット (30 07) | sc8850_usbflash.py | 解析の道具 (sc8850_bench.py ほか) 用 |
| PEEK / POKE (30 0A / 30 0B) | 同上 | 解析の道具用 (任意番地の読み書き) |
| LSP の読み出し・書き込み (30 0C / 30 0D) | 同上 | 解析の道具 (sc8850_lspdump.py、sc8850_lsptrack.py ほか) 用 |
| 起動画面 (純正のロゴの後の画像) | sc8850_splash.py | G0002〜G0006。**G0007 から入れる** (絵は改造 ROM の表示 splash_generic.pbm) |
| ALL の機種の上限の外からの切り替え (30 11) | sc8850_mapcap.py / usbflash.py | 専用の SysEx。ALL モードの仕様変更そのもの (パネルの ALL + INST MAP、規格の表示の反転) は G0007 から入れる |
| 起動時のサブ MCU との挨拶の時間切れと立ち上げ直し | sc8850_bootretry.py | 開発機の GP0 → RESET のダイオードが前提 |
| 液晶ビットマップの差分・即時表示 (20 1n / 21 / 22) | sc8850_bitmapfx.py | G0002 から。動画を送る専用の道具用。**G0008 から入れる** (ユーザー 2026-12-19、0157〜0179 で応答がよくなったため)。G0007 までは30 xx xx を USB 書き換えへ渡す小さな stub (0x2d2000) だけ残す |

フックしていたリテラル 4 つ (0x2748dc、0x274988、0x276338、0x2761f4) は Build 0063 / 純正の値に戻り、0x2d7400〜 と 0x2dd000〜0x2dffff は 0xff のまま。

## 残したもの (Build 系列と同じ)
直流カットの修正 (XP、EFX の LSP プログラム)、確定した不具合の修正 (sc8850_bugfix.py / bugfix2.py / peqfix.py / notefix.py)、
XG の維持・XG → GS ブリッジ・XG の追加 (xgkeep / xgbridge / xgextra)、G0006 から XG の校正 (xgbank / xgrev / xgcho / xgvar / xgvol / xgdisp / xgnrpn)、速さの改造 (speedup、servram、pronfast、resetfast ほか)、
画面 (modedisp、メーター 40 回/秒)、標準 USB-MIDI (usbmidi、G0003 から VID:PID は Roland の 0582:0003)、USB の入出力の軽量化 (usbfast / usbout)、
**USB での書き換え (30 00〜30 04 の 5 命令だけ)**。
USB の書き換えを残したので、Build 系列との行き来は今までどおり `tools/firmware/sc8850_usbflash_send.py send 像.bin` (差分だけ、10 秒ほど) でできる。

## 一覧
| 版 | もとにした Build | 中身 |
|---|---|---|
| [g0001](g0001/README.md) | 0067 | Build 0067 からメーター出力と診断の命令を除いた版 (起動画面・ビットマップの差分表示はあり、2026-10-12、エミュで確認、書き込まない) |
| [g0002](g0002/README.md) | 0067 | G0001 − 起動画面 − ビットマップの差分表示 (2026-10-12、エミュで確認、実機未)。配布物 local/dist/g0002/ |
| [g0003](g0003/README.md) | 0067 | G0002 + USB の VID:PID を Roland の 0582:0003 に (Linux の USB は捨てる、2026-10-12、実機未)。配布物 local/dist/g0003/ |
| [g0004](g0004/README.md) | 0069 | G0003 + #41 の修正 + ROM の吸い出し (命令 30 10)。配布の道具に DIN で流す `--din` と吸い出す `--dump` (2026-10-18、実機未)。配布物 local/dist/g0004/ |
| [g0005](g0005/README.md) | 0104 | G0004 + 発音の遅れの改良 (2026-10-21、実機で確認)。配布物 local/dist/g0005/ |
| [g0006](g0006/README.md) | 0146 | G0005 + XG の再生を MU1000 に合わせる校正 (エフェクト・音色・大きさ・NRPN・外からの GS の SysEx で XG を抜けない・XG の表示)。**データ ROM の差分と組** (配る道具の `--data`)。2026-10-23、エミュと同じ中身の 0146 で確認。配布物 local/dist/g0006/ |
| [g0007](g0007/README.md) | 0156 | G0006 + Build 0147〜0156 の汎用の分 (ALL モードの機種の上限と規格の表示の反転、確定した不具合 #21 / #27 / #39 / #40 / #42 / #43 / #44 / #45 の修正) + 改造 ROM の起動画面 (2026-12-16、エミュで確認、実機に書き込んで確認) |

## 配布 (純正アップデーターからの差分)
像そのものは配らず、Roland 純正のアップデーターに差分を当てる Python スクリプト 1 本 (標準ライブラリだけ) を配る。
`local/venv/bin/python tools/custom/sc8850_dist.py local/builds/generic/gNNNN/R01678145_generic_gNNNN.bin local/dist/gNNNN --name GNNNN --exe --mac --check local/firmware/stock_updater --sfx local/firmware/stock_updater_sfx/SC8850_MIDI.exe`
(`--mac`: Mac 版のコマンド、exe と同じ C。2026-10-19 から)
- 差分は「純正の像の別の場所からの写し」と「新しいバイト」の操作だけ (ひな形 tools/custom/dist_patcher_template.py)。純正アップデーターの復号は手元の吸い出しと同一 (md5 554d5997…)
- `--check` で、書き出したスクリプトで純正アップデーターから作ったアップデーター 17 本 (全部 / --skip-ff) と像が、ビルドのものとバイト単位で同じことを確かめる
- **内蔵 ROM (SH7016) から写したコードは差分に残る** (アップデーターに入っていないため写しで表せない): pronfast の 0x97c0〜0x9b74 と resetfast の 0x7abc〜、G0002 で約 1.1 KB。2026-10-12 にユーザーが「そのまま入れる」と決めた
- 配布の説明書は local/dist/gNNNN/README.md (版ごとに手で書く)
- **純正の入力は Roland の配布の SC8850_MIDI.exe のまま** (LHA の自己解凍、-lh5-。実行せずに自前で展開し、各ファイルの CRC を確かめる)。写しは local/firmware/stock_updater_sfx/。道具と同じフォルダーに置いて開くだけで、同じフォルダーに SC8850_GNNNN ができる。`sc8850_dist.py --sfx` で自己解凍ファイルからの作り直しも照合する
- **Windows 版の exe** (`--exe`): tools/custom/dist_patcher_win.c を i686-w64-mingw32-gcc (Homebrew の mingw-w64) で。C ランタイムなし (kernel32 / shell32 だけ、UCRT を避けて XP 以降で動く)、差分は patch_data.h として埋め込む。ドラッグ & ドロップで、純正のフォルダーの隣に SC8850_GNNNN を書き、読み戻して照合する。Mac では同じソースを試験用の層 (Windows API の置き換え) で動かして確かめる。G0002 の Windows での試験は g0002/Windows試験.md
