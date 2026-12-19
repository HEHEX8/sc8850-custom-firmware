# Build 0168 — 2026-12-19、実機は 0168

作り方は 0159 と同じ (--build 168)。0167 からの違い: パートのメーターのレベル 0x204e90 を詰めた形に (新しい sc8850_levelfast.py、MODS_NO_LEVELFAST=1 で外す)。
lcdfast の置き場を 0x2d2c00 から 0x2d5600 へ移した。

結果は local/analysis/other_tasks/README.md の「Build 0168」。
実機: SERV の 1 巡 2 パート 17.1、4 パート 31.8〜32.0 ms、smoke 正常、和音 32 音 46.5 ms。
