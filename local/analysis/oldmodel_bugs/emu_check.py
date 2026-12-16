#!/usr/bin/env python3
"""試験曲を純正の SC-8850 のエミュに流し、固まったかを見る。
曲の後に印 (mark) を置いて GS リセットと 1 音を送り、印より後に XP への書き込みがあれば「生きている」。

    local/venv/bin/python local/analysis/oldmodel_bugs/emu_check.py 曲.mid [...]
"""
import os
import subprocess
import sys
import tempfile

R = os.path.abspath(__file__).split('/local/')[0]
sys.path.insert(0, f'{R}/tools')
sys.path.insert(0, f'{R}/tools/common')
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402


def check(path):
    s = S.script(path, 1.0)
    s.lines.append('writes 1')
    s.lines.append('mark probe')
    s.midi(bytes.fromhex('f0 41 10 42 12 40 00 7f 00 41 f7'))
    s.wait(0.3)
    s.midi(bytes.fromhex('90 3c 64'))
    s.wait(0.3)
    tmp = tempfile.mkdtemp()
    tr = os.path.join(tmp, 't')
    p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(s.lines) + '\n', text=True, capture_output=True)
    # 固まると 0xf534 の読み戻しの待ちで同じレジスターだけを書き続ける (k127 で チップ 1 の 0x1500 だけ 18 万回)。
    # 生きていれば GS リセットと 1 音で多くのレジスターに書く
    regs, seen = set(), False
    for line in open(tr):
        if line.startswith('# ') and 'mark probe' in line:
            seen = True
        elif seen and line[:1].isdigit():
            f = line.split()
            regs.add((f[1], f[2]))
    exc = [x for x in p.stderr.splitlines() if x.startswith('X ')]
    return len(regs), exc


if __name__ == '__main__':
    for f in sys.argv[1:]:
        n, exc = check(f)
        print(f'{os.path.basename(f)}: {"生きている" if n > 2 else "固まった"} (印の後に書いたレジスターの種類 {n}、例外 {len(exc)})')
