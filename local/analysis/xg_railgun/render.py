#!/usr/bin/env python3
"""only my railgun (XG の SMF) を ROM の組み合わせごとにエミュで鳴らす (第 107 回、純正と改造の聴き比べ)。

    local/venv/bin/python local/analysis/xg_railgun/render.py SONG.mid NAME [OUTDIR]
NAME: stock (純正のプログラム + 純正のデータ ROM)、b105 (Build 0105 + 純正のデータ ROM)、b105xg2 (Build 0105 + xg2)、b106xg2 (Build 0106 + xg2)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', '..', 'tools'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_xgdata_check as C  # noqa: E402

ROOT = X.ROOT
B105 = os.path.join(ROOT, 'local', 'builds', 'build105', 'R01678145_custom_b0105.bin')
B106 = os.path.join(ROOT, 'local', 'builds', 'build106', 'R01678145_custom_b0106.bin')
B107 = os.path.join(ROOT, 'local', 'builds', 'build107', 'R01678145_custom_b0107.bin')
XG3 = os.path.join(ROOT, 'local', 'builds', 'xgdata', 'sc8850_data_xg3.bin')
B108 = os.path.join(ROOT, 'local', 'builds', 'build108', 'R01678145_custom_b0108.bin')
XG2 = os.path.join(ROOT, 'local', 'builds', 'xgdata', 'sc8850_data_xg2.bin')
FULL = '/private/tmp/claude-501/-Users-~-Documents-Claude-SC8850-Analysis/f07a9ea0-1e02-4437-83ba-c42c4eb11da0/scratchpad/b106_fullwet.bin'   # 量の曲線を全部 127 にした写し (比べ用)
SETS = {'fullwet': (XG2, FULL), 'stock': (None, None), 'b105': (None, B105), 'b105xg2': (XG2, B105), 'b106xg2': (XG2, B106), 'b107xg3': (XG3, B107), 'b108xg3': (XG3, B108)}
VAR = '/private/tmp/claude-501/-Users-~-Documents-Claude-SC8850-Analysis/f07a9ea0-1e02-4437-83ba-c42c4eb11da0/scratchpad'   # 第 110 回の候補 (local/analysis/xg_senbon/variants.py で組み立てた作業用の像)
for _v in ('v_filt', 'v_half', 'v_filthalf'):
    SETS[_v] = (XG3, os.path.join(VAR, _v, 'R01678145_custom_b0107.bin'))

if __name__ == '__main__':
    smf, name = sys.argv[1], sys.argv[2]
    data, prog = SETS[name]
    X.ROMS = C.romdir(data, prog)
    outdir = sys.argv[3] if len(sys.argv) > 3 else os.path.dirname(os.path.abspath(__file__))
    out = os.path.join(outdir, f'{name}.wav')
    dur, peak = S.render(smf, out)
    print(name, f'{dur:.1f} s')
