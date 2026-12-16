#!/usr/bin/env python3
"""配布の道具 (Python 版) の流れを、本体を調べる部分だけ差し替えて動かす (本体の状態ごとの分かれ道を確かめる)。

    python3 local/analysis/dist_ui/fake_probe.py 道具.py 状態

状態: none (USB で見えない) / stock (見えるが書き込み部が答えない) / old (G0001〜G0003) / g0005 / dev (開発版 113C) / newer (G0009)"""
import importlib.util, sys

tool, state = sys.argv[1], sys.argv[2]
spec = importlib.util.spec_from_file_location('tool', tool)
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)
R = {'none': dict(found=False, ours=False, ver=None, build=None, data=None),
     'stock': dict(found=True, ours=False, ver=None, build=None, data=None),
     'old': dict(found=True, ours=True, ver=None, build=None, data=None),
     'g0005': dict(found=True, ours=True, ver=0x113A, build=0x0005, data=(0x112A, 1)),
     'dev': dict(found=True, ours=True, ver=0x113C, build=0x0156, data=(0x112C, 3)),
     'newer': dict(found=True, ours=True, ver=0x113A, build=0x0009, data=(0x112A, 1))}[state]
t.probe = lambda port: dict(R)
t.prog_write = lambda img, port: print('      (試し: prog_write を呼んだ)') or (_ for _ in ()).throw(t.Cancelled())
sys.argv = [tool]
t.main()
