# RTOS の管理区画 (内蔵 RAM 0xfffff000〜0xfffff374) の調べ (2026-12-19、Build 0172〜0173)

TCB を DRAM へ並べ替えて内蔵 RAM を空け、SERV の枠のループを置く改造 (tools/custom/sc8850_tcbmove.py) のための調べ。
結果は local/builds/build172/README.md と build173/README.md、local/analysis/other_tasks/README.md。

- wmap.py: 区画への書き込みを、起動から曲の途中まで番地ごとに数える (誰がどこを使うか)
- lits.py: 像の中で、区画を指す本物の定数 (mov.l @(disp,PC) で読まれている 4 B) を探す (並べ替えで直す定数の洗い出し)
- bootexc.sh: 環境変数を付けて組み、起動 2 秒の CPU の例外を数える (並べ替えの切り分け)
