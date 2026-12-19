#!/usr/bin/env python3
"""DMA の写しと CPU の写しを BENCH で測る (Build 0160、第 118 回)。  dmabench.py hw|emu [像]"""
import json
import sys
sys.path.insert(0, 'tools/firmware'); sys.path.insert(0, 'tools'); sys.path.insert(0, 'tools/custom')
import toolpath  # noqa: E402,F401
import sc8850_bench as B  # noqa: E402
import sc8850_usbflash as UF  # noqa: E402

IDS = [i for i, t in enumerate(UF.BENCH_TESTS) if t[0] in ('dmacp', 'cp4', 'cp8', 'copyn', 'empty') ]
real = B.requests
B.requests = lambda dma, only=None: real(dma, IDS if only is None else only)
if sys.argv[1] == 'hw':
    t = B.results(B.H.talk(B.requests(False), listen=1.5, gap_ms=100))
else:
    t = B.run_emu(sys.argv[2], False)
B.show(t)
if len(sys.argv) > 3:
    json.dump(t, open(sys.argv[3], 'w'), ensure_ascii=False, indent=1)
