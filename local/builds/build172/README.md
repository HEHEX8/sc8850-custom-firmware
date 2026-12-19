# Build 0172 — 2026-12-19、実機は 0172

作り方は 0159 と同じ (--build 172)。0170 からの違い: RTOS の TCB の並べ替え (新しい tools/custom/sc8850_tcbmove.py、MODS_NO_TCBMOVE=1 で外す)。
6 つのタスクの TCB を DRAM へ、SERV の TCB を 0xfffff110 へ移し、空いた内蔵 RAM 0xfffff1dc-0xfffff374 に SERV の枠のループを置く (初めの 1 巡で写す)。

実機: SERV の 1 巡 2 パート 16.4〜16.7、4 パート 30.9〜31.1、8 パート 31.0〜31.1 ms (0170 より −3 %)。和音 32 音 46.6 ms ほか遅れは 0170 と同じ。smoke 正常。USB の書き換えも通る。
(0171 は既定に入れない試し。)

結果は local/analysis/other_tasks/README.md の「内蔵 RAM の取り合いを洗い直す」。
