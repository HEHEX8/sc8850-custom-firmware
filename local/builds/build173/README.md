# Build 0173 — 2026-12-19、実機は 0173

作り方は 0159 と同じ (--build 173)。0172 からの違い: tcbmove の 2 段目 (既定)。USB0 のほかの TCB をすべて DRAM へ出し、
空いた内蔵 RAM 0xfffff0cc-0xfffff374 に SERV の枠のループとボイスのループの後半を置く。USB の送りの判定 (present) も直した。

実機: SERV の 1 巡 2 パート 15.5〜15.6、4 パート 29.9〜30.3、8 パート 29.3〜30.3 ms (0172 より −4〜6 %)。遅れは 0170 / 0172 と同じ。smoke 正常。USB の書き換えも通る。

結果は local/analysis/other_tasks/README.md の「内蔵 RAM の取り合いを洗い直す」。
