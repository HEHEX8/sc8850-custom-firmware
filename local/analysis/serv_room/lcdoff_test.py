#!/usr/bin/env python3
"""Build 0158: F1 + F4 で液晶が消え、もう一度で戻るか、消している間のキーが捨てられるかをエミュで見る。

    SC8850_ROMS=<0158 の組> local/venv/bin/python local/analysis/serv_room/lcdoff_test.py
"""
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
for p in ('tools', 'tools/common'):
    sys.path.insert(0, str(HERE.parents[2] / p))
import toolpath  # noqa: E402,F401
import sc8850_ui as U  # noqa: E402

u = U.Ui()
u.wait(2.5)
u.midi(bytes.fromhex('903c64'))
u.wait(0.3)
u.shot('1_before')
u.press('F1', 'F4')
u.wait(0.3)
u.shot('2_off')
u.press('Edit')                 # 消している間の押下は捨てる (EDIT 画面に入らない)
u.wait(0.3)
u.shot('3_off_edit')
u.press('F1', 'F4')
u.wait(0.5)
u.shot('4_on')
u.press('F4', 'F1')             # 逆の順でも
u.wait(0.3)
u.shot('5_off2')
u.press('F4', 'F1')
u.wait(0.5)
u.shot('6_on2')
out = HERE / 'work' / 'lcdoff_test'
u.run(str(out))
for n in u.shots:
    img = U.pbm(str(out / f'{n}.pbm'))
    print(f'{n:12s} 黒いドット {int(np.sum(img))}')
