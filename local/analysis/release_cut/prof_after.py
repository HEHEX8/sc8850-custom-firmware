# 映像の SMF の後、何もしない 2 秒間の CPU の居場所と液晶を取る (2026-12-19)
#   SC8850_ROMS=... python prof_after.py 映像.mid 出力の頭
import os, sys, subprocess, tempfile, collections
R = os.path.abspath(__file__).split('/local/')[0]; sys.path[:0] = [f'{R}/tools', f'{R}/tools/common']
import toolpath  # noqa
import smf_to_xptrace as S
X = S.X
s = S.script(sys.argv[1], tail=3.0)
L = [('midip 0 ' + l[5:] if l.startswith('midi ') else l) for l in s.lines]
out = sys.argv[2]
L += [f'lcd {out}_a.pbm', 'profile 1 97', 'wait 64000', 'profile 0', f'lcd {out}_b.pbm']
tr = out + '.trace'
subprocess.run([X.DRIVER, os.environ['SC8850_ROMS'], X.WAVE, tr], input='\n'.join(L) + '\n', text=True, capture_output=True)
h = collections.Counter(); tot = 0
for l in open(tr, errors='replace'):
    p = l.split()
    if p[:1] == ['Q'] and len(p) >= 5:
        n = int(p[4]); h[int(p[1], 16) & ~0xff] += n; tot += n
print(sys.argv[1].split('/')[-1], '計', tot)
for k, n in h.most_common(12): print(f'  {k:08x} {n / tot * 100:5.1f} %')
os.remove(tr)
