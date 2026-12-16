# Build 0093 (= Build 0092 + BENCH の項目 48〜58: 内蔵 ROM の上のコードの重さ) — 実機未試験 (実機が戻ったら)

2026-10-21 作成。作り方: `local/venv/bin/python tools/custom/sc8850_build_custom.py local/builds/build93 --build 93 --splash local/firmware/splash/splash_user2.png --splash-ms 2000 --lsp`

## なぜ
実機 0092 の発音の遅れは、エミュより約 2 % 長い (local/analysis/latency_tuning/hw_b92/README.md、1 音あたり約 32 µs)。
塊の処理の最初の 50 ms は内蔵 ROM の上が 64 %、フラッシュが 35 % (エミュの PC の標本)。BENCH 16 (内蔵 ROM のコピー 0x780) は実機が 2.0 % 遅く、
同じ読み書きを内蔵 RAM の上のコードで行う BENCH 30 は 0.4 % しか違わない → 内蔵 ROM の上で動くこと自体の重さを疑う。

## 変更 (tools/custom/sc8850_usbflash.py の BENCH_TESTS、0092 との違いは BENCH の表・ループと版・日時・検査和だけ)
| 番号 | 中身 | エミュ (ステート / 周) |
|---|---|---|
| 48 | 内蔵 ROM 0x9468 (rts, nop) を 4 回呼ぶ | 83.00 |
| 49 | 0x946c (ALU 5 命令) を 4 回 | 99.00 |
| 50 | 0x9478 (ROM の定数の PC 相対ロード) を 4 回 | 89.00 |
| 51 | 0x948a (DRAM のバイトの読み出し) を 4 回 | 99.67 |
| 52〜55 | コピー 0x780 を 0 / 4 / 16 / 64 バイト (DRAM → DRAM) | 36.00 / 47.31 / 80.54 / 213.43 |
| 56 | コピー 0x780 で 64 バイト (フラッシュ → DRAM) | 236.58 |
| 57・58 | 48・49 を内蔵 RAM の上のループから | 28.00 / 44.00 |

## 実機でやること
1. `usbflash_send.py send local/builds/build93/R01678145_custom_b0093.bin` (差分は BENCH の領域だけ)
2. `sc8850_bench.py hw --out hw_b93.json` → `compare` でエミュ (local/analysis/latency_tuning/hw_b92/emu/bench_b93.json) と比べる
3. どの項目で実機が重いかで、エミュの内蔵 ROM の命令の取り込み・分岐・データの読み書きの数え方を直し、hw_b92 の録音と遅れが合うかを確かめる
