# Build 0165 — 2026-12-19、実機は 0165

作り方は 0159 と同じ (--build 165)。0164 からの違い: servtight の 5 で枠のループ 0x21f588 をまるごと作り直した (フラッシュ 0x2d1c00、
slotskip の検査と枠の処理を取り込み、空の枠は 2 つずつ見る。外すときは SERVTIGHT_NO_SLOT2=1)。
結果は local/analysis/serv_room/README.md の「Build 0165」: 実機の SERV の 1 巡 2 パート 17.8 → 17.4 ms、8 パート 33.2 → 32.5 ms。
