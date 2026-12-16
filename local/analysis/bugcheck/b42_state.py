#!/usr/bin/env python3
"""#42 の修正の安全の確かめ (2026-12-16): SMF をエミュで鳴らし、曲の終わり (--tail 秒の後) の RAM を読んで、
空きボイス (0x10004ac、128 のはず)、64 パートの音の列 (+0x254 / +0x258)・今の音 (+0x26c)・音の数 (+0x426) がすべて 0 か、を出す。
音の列を隠したまま戻し損ねると、ここに残りが出る。曲の途中で固まると RAM の時刻が進まない (xptrace の出力が短い)。
最長秒を渡すと、曲をその時刻で切り (鳴っている音は止めない)、全チャンネルに All Notes Off を送ってから tail 秒待つ。
最後に GS RQ1 (40 00 04、マスター・ボリューム) を 2 回送り (XG のときは 1 回目で抜けるだけ)、返事が来るか (固まっていないか) も出す。
    SC8850_ROMS=... local/venv/bin/python local/analysis/bugcheck/b42_state.py SONG.mid [tail 秒] [最長秒]"""
import os, sys, subprocess, tempfile, struct
HERE = os.path.dirname(os.path.abspath(__file__)); ROOT = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
sys.path.insert(0, os.path.join(ROOT, 'tools', 'common')); sys.path.insert(0, os.path.join(ROOT, 'tools'))
import smf_to_xptrace as S
X = S.X
song = sys.argv[1]; tail = float(sys.argv[2]) if len(sys.argv) > 2 else 6.0
maxsec = float(sys.argv[3]) if len(sys.argv) > 3 else None
s = S.script(song, 0)
if maxsec:
    out, t = [], 0
    for l in s.lines:
        if l.startswith('wait '):
            t += int(l.split()[1]) / 32000
            if t > maxsec: break
        out.append(l)
    s.lines = out + [f'midip {p} ' + f'{0xb0 | c:02x} 7b 00' for p in range(4) for c in range(16)] if any(l.startswith('midip') for l in out) else \
              out + ['midi ' + f'{0xb0 | c:02x} 7b 00' for c in range(16)]
s.wait(tail)
tmp = tempfile.mkdtemp(); ram = os.path.join(tmp, 'r.bin')
s.lines += ['midi f0 41 10 42 11 40 00 04 00 00 01 3b f7', 'wait 6400'] * 2 + ['midiout', f'dumpram {ram}']
p = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), os.path.join(tmp, 'a.raw')], input='\n'.join(s.lines) + '\n',
                   text=True, capture_output=True, env=dict(os.environ, XPTRACE_EXC='1'))
m = open(ram, 'rb').read()
u16 = lambda a: struct.unpack('>H', m[a - 0x1000000:a - 0x1000000 + 2])[0]
u32 = lambda a: struct.unpack('>I', m[a - 0x1000000:a - 0x1000000 + 4])[0]
base = u32(0x1052850)
left = []
for i in range(64):
    sl = base + 0x450 * i
    v = (u32(sl + 0x254), u32(sl + 0x258), u32(sl + 0x26c), m[sl + 0x426 - 0x1000000])
    if any(v): left.append((i, [hex(x) for x in v]))
dur = os.path.getsize(os.path.join(tmp, 'a.raw')) / 8 / 32000
rq = any(l.startswith('MU') and '40 00 04' in l for l in open(os.path.join(tmp, 't')))
exc = [l for l in p.stderr.splitlines() if l.startswith('X ')]
print(f'{os.path.basename(song)[:40]}: 長さ {dur:.1f} s、RQ1 の返事 {"あり" if rq else "なし"}、例外 {len(exc)}、空きボイス {u16(0x10004ac)}、残りのあるパート {len(left)} {left[:4]}')
