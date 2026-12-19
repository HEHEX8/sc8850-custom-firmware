# Build 0171 — 2026-12-19 (試し、既定では入れない)

0170 に、内蔵 RAM の割り振りの入れ替え (案 A、tools/custom/sc8850_ramswap.py) を入れた像。組むときは MODS_RAMSWAP=1。
実機で SERV の 1 巡は −3 %、発音の遅れは和音 32 音 +1.2 ms・奪い取り 32 音 +3 ms・空き 32 音 +2.6 ms。実機は 0170 に戻した。

結果は local/analysis/other_tasks/README.md の「内蔵 RAM の取り合いを洗い直す」。試し 1 (枠のループだけ、MODS_SLOT2RAM=1) は local/builds/exp171a。
