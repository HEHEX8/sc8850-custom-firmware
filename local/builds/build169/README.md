# Build 0169 — 2026-12-19、実機は 0169

作り方は 0159 と同じ (--build 169)。0168 からの違い: 演奏画面のメーターの 1 回分 0x293cd2 を 1 つのループに (新しい sc8850_meterloop.py、MODS_NO_METERLOOP=1 で外す)。

結果は local/analysis/other_tasks/README.md の「Build 0169」。
実機: SERV の 1 巡 2 パート 17.0〜17.1、4 パート 31.9〜32.1 ms、smoke 正常、和音 32 音 46.5 ms。
