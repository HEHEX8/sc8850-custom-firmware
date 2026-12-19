# 配布の道具の画面と分かれ道の試し (2026-12-16〜19)

配布の道具 (tools/custom/dist_patcher_template.py = Python 版、tools/custom/dist_patcher_win.c = exe と Mac 版) の画面と、本体の状態ごとの分かれ道を試す。
結果は local/builds/generic/g0007/README.md と g0008/README.md。

- drive.py: 道具を疑似端末で動かし、問いに決まった答えを返して画面を記録する (`drive.py LOG 答え1,答え2,... -- 命令 ...`)
- fake_probe.py: Python 版の本体を調べる部分を差し替えて、状態 (none / stock / old / g0005 / dev / newer) ごとの分かれ道を通す
- ansi_html.py: drive.py の記録 (ANSI の色つき) を見たままの HTML に描き直す
- edit_c.py: C 版を 1 つの流れ・丁寧な文・色つきの画面に組み直した編集 (一度だけ当てた。前の形は dist_patcher_win.before.c)
