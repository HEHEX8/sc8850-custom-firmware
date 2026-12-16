# ノート・オフだけの塊: 60 パートで 1 音ずつ伸ばし、時刻 T に 60 通のノート・オフ + D16 の目印。遅れと関数ごとの時間
import sys,os,subprocess,tempfile,collections
sys.path.insert(0,'tools'); import toolpath
import numpy as np
import sc8850_burstbench as BB, sc8850_latency as L, sc8850_bench as B, xp_probe as X, sc8850_load as LD
img=sys.argv[1]; prog=int(sys.argv[2]) if len(sys.argv)>2 else 48
SR=32000; ev=[]; at=lambda s,l: ev.append((int(s*SR),l))
for p in range(4): at(0.1,f'midip {p} f0 41 10 42 12 40 00 7f 00 41 f7')
ps=BB.parts()
for i,(p,c) in enumerate(ps): at(0.5+0.002*i,f'midip {p} {0xc0|c:02x} {prog:02x}')
at(0.7,'midip 3 cf 00')
probes=[]; t=1.0
for r in range(4):
    for i,(p,c) in enumerate(ps): at(t+0.002*i,f'midip {p} {0x90|c:02x} {60+r:02x} 64')
    t+=0.5
    for p,c in ps: at(t,f'midip {p} {0x80|c:02x} {60+r:02x} 00')
    at(t,f'midip 3 9f 6c 7f'); probes.append(int(t*SR)); at(t+0.1,'midip 3 8f 6c 00')
    t+=0.5
ev.sort(key=lambda e:e[0]); out=['writes 1'];now=0
for s,l in ev:
    if s>now: out.append(f'wait {s-now}'); now=s
    out.append(l)
out.append('wait 16000')
L.ROMS=B.emu_roms(img); ons,_=L.run(out)
lat=[(ons[np.searchsorted(ons,p+L.BOOT)]-p-L.BOOT)/SR*1000 for p in probes]
print('ノート・オフ 60 通 + 目印: 遅れ ms',[round(x,1) for x in lat])
