#!/usr/bin/env python3
"""演奏画面のメーター: 元の 0x293cd2 と meterloop の新しいループを、曲の同じ時点から同じ回数呼び、RAM 全体を比べる (2026-12-19、Build 0169)。

    local/venv/bin/python local/analysis/other_tasks/meterloop_eq.py SONG.mid 秒,秒,... NEW.bin [回数] [間の待ち]
NEW.bin の 0x293cd2 の跳び口を元に戻した像 (新しいループは置いたまま) で流す。各時点で [callram 関数; wait 間] を回数だけ
繰り返してから RAM を吐き出す。callram は RAM の変化を残し、時刻は戻すので、2 つの関数が同じことをすれば RAM は同じになる。
新しいループの命令ごとの通った回数 (codetrace) も数え、通らなかった命令を出す (遅延枠の命令は数えに出ない)。
OFFPARTS=1: 呼ぶ前に 3 つおきのパートの設定のバイト (パートの表 0x103b674 + 1104 x パート + 0x39e) を 0 にして、棒を消す道を通す。
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for p in ('tools', 'tools/common', 'tools/firmware', 'tools/custom'):
    sys.path.insert(0, str(ROOT / p))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import smf_to_xptrace as S  # noqa: E402
import sc8850_bench as B  # noqa: E402
import sc8850_meterloop as ML  # noqa: E402

smf, times, new = sys.argv[1], [float(x) for x in sys.argv[2].split(',')], sys.argv[3]
reps = int(sys.argv[4]) if len(sys.argv) > 4 else 30
gap = int(sys.argv[5]) if len(sys.argv) > 5 else 0   # 0: 呼び出しの間で時間を進めない (曲を進めると 2 つの実行の時間がずれて分かれる)
img = bytearray(open(new, 'rb').read())
old = open(os.environ.get('OLDIMG', str(ROOT / 'local/builds/build168/R01678145_custom_b0168.bin')), 'rb').read()
img[ML.ENTRY - ML.BASE:ML.ENTRY - ML.BASE + 10] = old[ML.ENTRY - ML.BASE:ML.ENTRY - ML.BASE + 10]
timg = tempfile.mktemp(suffix='.bin')
open(timg, 'wb').write(img)


def run(fn):
    d = tempfile.mkdtemp()
    pend = [(int(t * 32000), k) for k, t in enumerate(times)]
    out, t = [], 0
    for l in S.script(smf, tail=0.5).lines[1:]:
        if l.startswith('wait '):
            n = int(l.split()[1])
            while pend and t < pend[0][0] <= t + n:
                m, k = pend.pop(0)
                poke = [f'pokeram {0x103b674 + x * 1104 + 0x39e:x} 00' for x in range(0, 64, 3)] if os.environ.get('OFFPARTS') else []
                out += [f'wait {m - t}'] + poke + [x for _ in range(reps) for x in ([f'callram {fn:x} 0 0 0 0'] + ([f'wait {gap}'] if gap else []))] + [f'dumpram {d}/r{k}.bin']
                n -= m - t
                t = m
            out.append(f'wait {n}')
            t += n
        else:
            out.append(l)
        if not pend:
            break
    tr = tempfile.mktemp()
    pre = ['codetrace 1'] if fn == ML.ORG else []
    post = ['codetrace 0'] if fn == ML.ORG else []
    subprocess.run([X.DRIVER, B.emu_roms(timg), X.WAVE, tr], input='\n'.join(['writes 0'] + pre + out + post) + '\n', text=True, capture_output=True)
    cov = {}
    if os.path.exists(tr):
        for l in open(tr):
            if l.startswith('C '):
                _, a, n = l.split()
                cov[int(a, 16)] = int(n)
        os.remove(tr)
    return [open(f'{d}/r{k}.bin', 'rb').read() for k in range(len(times))], cov


ra, _ = run(ML.ENTRY)
rb, cov = run(ML.ORG)
os.remove(timg)
for t, a, b in zip(times, ra, rb):
    # タスクの積み (0x1050000〜0x1051800: PLAY / DISP / MAIN / POLL / EFCT / idle) は除く。callram の積みもここに来る
    diff = [i for i in range(len(a)) if a[i] != b[i] and not (0x50000 <= i < 0x51800)]
    blocks = sorted({(0x1000000 + i) >> 6 << 6 for i in diff})
    print(f'{t:6.1f} 秒: RAM の違い {len(diff)} B' + (f' (64 B の区画 {len(blocks)}: ' + ' '.join(f'{b:x}' for b in blocks[:24]) + ')' if diff else ''))
code, _ = ML.SA.assemble(ML.ORG, ML.CODE.format(draw=ML.DRAW, **{k: int.from_bytes(img[a - ML.BASE:a - ML.BASE + 4], 'big') for k, a in ML.LITS.items()}))
end = code.find(b'\x00\x0b')   # (目安) rts の前まで
miss = [a for a in range(ML.ORG, ML.ORG + len(code), 2) if a not in cov]
print('新しいループで通らなかった命令の番地 (定数の置き場を含む):', ' '.join(f'{a:x}' for a in miss[:40]))
if os.environ.get('COV'):   # COV=1: 通った回数を番地ごとに
    print(' '.join(f'{a:x}:{cov.get(a, 0)}' for a in range(ML.ORG, ML.ORG + len(code), 2)))
