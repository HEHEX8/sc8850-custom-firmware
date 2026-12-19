# Build 0170 — 2026-12-19、実機は 0170

作り方は 0159 と同じ (--build 170)。0169 からの違い: 1 ビットの絵を裏の絵へ描く 0x27380c を速く (新しい sc8850_blitfast.py、MODS_NO_BLITFAST=1 で外す)。

結果は local/analysis/other_tasks/README.md の「Build 0170」。
実機: SERV の 1 巡 2 パート 17.1〜17.2、4 パート 31.7〜32.0 ms、smoke 正常、和音 32 音 46.6 ms。
