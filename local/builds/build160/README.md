# Build 0160 (= Build 0159 + BENCH に DMA の写しの試験) — 2026-12-18、実機は 0160

作り方は 0159 と同じ (--build 160)。違いは tools/custom/sc8850_usbflash.py の BENCH の試験 59〜62 (dmacp / cpucp) だけで、普段の動きは 0159 と同じ。
結果は local/analysis/serv_room/README.md の「DMA に任せる試し」: DMA は 1 ロング 12.1 ステート + 約 150 で、内蔵 ROM の写し (11.2) より遅い。見送り。
