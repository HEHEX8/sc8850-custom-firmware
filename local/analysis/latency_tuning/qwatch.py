# 曲の区間で、各行列の頭 (+18) と尾 (+16) を 1 ms ごとに読む。使い方: qwatch.py IMAGE SMF T0 T1
import sys,os,subprocess,tempfile
sys.path.insert(0,'tools'); import toolpath
import smf_to_xptrace as S, sc8850_bench as B, xp_probe as X, sc8850_latency as LT
img,smf,t0,t1=sys.argv[1],sys.argv[2],float(sys.argv[3]),float(sys.argv[4])
LT.PROBE_PORT,LT.PROBE_CH=3,14
song=S.script(smf,tail=0.5).lines[1:]
lines,probes=LT.merge(song,0.1,t1+0.3)
Q=0x1020334
reads=[f'peek16 {Q+104*k+o:x}' for k in range(6) for o in (16,18)]
out=[];t=0;a,b=int(t0*32000),int(t1*32000);nxt=a
for l in lines:
    if l.startswith('wait '):
        n=int(l.split()[1])
        while nxt<=b and t+n>=nxt:
            out+=[f'wait {nxt-t}']+reads; n-=nxt-t; t=nxt; nxt+=32
        out.append(f'wait {n}'); t+=n
        if t>b+3200: break
    else: out.append(l)
p=subprocess.run([X.DRIVER,B.emu_roms(img),X.WAVE,'/dev/null'],input='\n'.join(['writes 0']+out)+'\n',text=True,capture_output=True)
v=[int(l.split()[2],16) for l in p.stdout.splitlines() if l.startswith('K ')]
sizes=[2048,2048,1,256,256,256]
prev=None
for i in range(0,len(v)-11,12):
    row=v[i:i+12]; fill=[(row[2*k+1]-row[2*k])%sizes[k] for k in range(6)]
    if fill!=prev: print(f'{t0*1000+i//12:8.0f} ms 詰まり {fill}')
    prev=fill
