#!/usr/bin/env python3
"""SYSTEM つなぎの量の扱いの候補を、橋渡し (tools/custom/sc8850_xgbridge.py) の源を置き換えて組み立てる (第 110 回、比べ用)。

    local/venv/bin/python local/analysis/xg_senbon/variants.py 候補 OUTDIR
候補: filt (最大の送りの半分未満のパートには挿さない)、half (歪み系の Drive を P1 x F / 128 に)、filthalf (両方)
"""
import os
import sys

sys.path.insert(0, os.path.abspath(__file__).split('/local/')[0] + '/tools')
import toolpath  # noqa: E402,F401
import sc8850_xgbridge as XB  # noqa: E402

FILT = [('''            tst     r3,r3
            bt.far  aa_sw                   ; 送りがどこにも無い: 量は出さない (挿すパートも無い)''',
         '''            mov     r3,r0
            mov.b   r0,@(12,r11)            ; 候補: 最大の送りを覚える
            tst     r3,r3
            bt.far  aa_sw                   ; 送りがどこにも無い: 量は出さない (挿すパートも無い)'''),
        ('''            mov.l   #SENDS,r1
            mov     r9,r0
            mov.b   @(r0,r1),r0
            tst     r0,r0
            bt      aa_want''',
         '''            mov.l   #SENDS,r1
            mov     r9,r0
            mov.b   @(r0,r1),r0
            tst     r0,r0
            bt      aa_want
            extu.b  r0,r0
            add     r0,r0                   ; 候補: 送り x 2 が最大に届かないパートには挿さない
            mov     r0,r2
            mov.b   @(12,r11),r0
            extu.b  r0,r0
            cmp/hs  r0,r2
            bf      aa_want''')]
HALF = [('''            shlr2   r0
            shlr2   r0
            shlr2   r0                      ; P1 x F / 64''', '''            shlr2   r0
            shlr2   r0
            shlr2   r0
            shlr    r0                      ; 候補: P1 x F / 128''')]

name, out = sys.argv[1], sys.argv[2]
reps = {'filt': FILT, 'half': HALF, 'filthalf': FILT + HALF}[name]
for old, new in reps:
    assert XB.SRC.count(old) == 1, old[:40]
    XB.SRC = XB.SRC.replace(old, new)
import sc8850_build_custom as BC  # noqa: E402
print(BC.build(out, 107, '2026-10-21T22:00:00', True, None, 2000, True))
