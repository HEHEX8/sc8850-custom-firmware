# Build 0079 (= Build 0077 + 速くした ROM の吸い出し + USB の VID:PID を Roland の 0582:0003 に)

2026-10-19 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build79 --build 79 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`
(吸い出しの命令 30 10 はこの版から Build 系列にいつも入る。入れないときは `--no-romdump`)

- ROM の吸い出し (tools/custom/sc8850_romdump.py): 本体を内蔵 RAM で動かし、作るのと送るのを重ねる。PC 側は 1024 通ずつ頼む
- USB の VID:PID を汎用版と同じ Roland の 0582:0003 に (Linux では USB の MIDI が使えない)
- 中身は R0003 (local/builds/romdump/r0003/) と同じ。違いは版の表示・日時・検査和の 10 B

## 実機 (2026-10-19)
- USB で書き込み 14 s (自動の再起動)、全ページ一致。Mac で 0582:0003 と見える。データ ROM 256 KiB の吸い出しが一致
- 速さ (R0002 で測ったもの): データ ROM 2 MiB 28 s、波形 ROM 32 MiB 465 s (前は 770 s)、全量一致
