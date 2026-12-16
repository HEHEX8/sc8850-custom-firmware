# Build 0086 (= Build 0085 + 内蔵 RAM の入れ替え: SERV の枠のループをフラッシュに戻し、ノート・オンの経路の 3 つを内蔵 RAM に)

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build86 --build 86 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (tools/custom/sc8850_servram.py の NOTE_PATH)
- 内蔵 RAM の像から SERV の枠のループ 0x21f588 と stub (256 B) を外す (フラッシュの元のループが、内蔵 RAM の速いコピー copy68 を呼ぶ: 定数 0x21f650)。
  枠のループは SERV の 1 巡の約 4 % で、改造を 1 本ずつ外した試験では SERV のコードの内蔵 RAM 化は塊の遅れに効いていなかった
- 空いた所に: notefix の速い道 (3 つの入口と判定。選び直しはフラッシュの notefix へ)、0x20478e (スロット番号 → 番地、関数表の欄 0x1000590 から)、
  0x20411a (MIDI の受信リングから 8 B、ASGN の本体の定数 0x21f920 から)。像は 1140 B (stackfit の 0xfffff810 までに収まる)
- 0085 との違いは servram の像とローダー、表 (0x200400 / タスク / 関数表 / 0x21f650 / 0x21f740 / 0x21f74c / 0x21f920)、版・日時・検査和

## エミュ (tools/firmware/sc8850_burstbench.py)
| | 奪い取り 32 音 | 60 音 | 空き 32 音 | 60 音 | SERV の 1 巡 90 % (SERV_RATE 20 s) |
|---|---|---|---|---|---|
| 0085 | 68.4 | 105.8 | 77.6 | 111.7 | 30.4 |
| 0086 | 63.9 | 97.2 | 72.7 | 106.7 | 31.8 |
- 回帰 (sc8850_build_check.py、基準 0085、8 曲): XP の書き込み一致、例外 0。XG の追加機能の試験 ALL OK。#30 のブラック MIDI で固まらない (40 s 後の RQ1 に返事)
- スタック (64 パートのデモ 60 s): ASGN 260 / PRON 208 / SERV 224 B 使用、余裕 140 / 76 / 76 B

## 実機
- 未
