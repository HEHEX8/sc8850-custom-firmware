# Build 0096 (= Build 0095 + ASGN の受信リングの 8 B 読み出し 0x20411a を内蔵 RAM に) — 実機未試験

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build96 --build 96 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## 変更 (tools/custom/sc8850_servram.py の RING8_RAM)
- 0x20411a-0x20416a (ASGN が MIDI の受信リングから 8 B 読む、定数 0x21f920 から呼ばれる) を内蔵 RAM に写し、0x21f920 を写しへ
  (写す範囲はほかの改造で書き換わっていないことを確かめた)
- 内蔵 RAM の像 1080 → 1176 B、ASGN のスタック 500 → 404 B (最大 312 B: Bad Apple、余り 92 B)

## エミュ (ms)
| | 0095 | 0096 |
|---|---|---|
| 和音 8 / 32 音 | 14.16 / 51.12 | 14.12 / 50.92 |
| 奪い取り 32 / 60 音 | 52.38 / 76.06 | 52.17 / 75.73 |
| 空き 32 音 | 63.00 | 61.42 (−2.5 %) |
| デモ 中央値 / 90 % / 99 % | 4.4 / 21.1 / 52.0 | 4.3 / 20.8 / 51.7 |
| Bad Apple 90 % / 99 % | 10.0 / 24.1 | 9.5 / 24.4 |

- 奪い取りの試験のキー・オン 992 回は 0095 と一致。ブラック MIDI のあとの RQ1 は返事あり、起動は同じ
