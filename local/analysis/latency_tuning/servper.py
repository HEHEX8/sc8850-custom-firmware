# SERV の巡回 (0x21f65c の入口) の間隔を測る (2026-10-21)。使い方: servper.py IMAGE SMF 秒 [SERV のスタックの上端 (既定 0xfffffbf4)]
# 0x21f65e (sts.l pr) がスタックに積む書き込みの時刻を XPTRACE_WRITEPC で拾う。初めに 2 s 流してその番地を見つけ、次に 4 B だけ見張る
import sys,os,subprocess,collections
sys.path.insert(0,'tools'); import toolpath
import smf_to_xptrace as S, sc8850_bench as B, xp_probe as X
img,smf,sec=sys.argv[1],sys.argv[2],float(sys.argv[3])
top=int(sys.argv[4],16) if len(sys.argv)>4 else 0xfffffbf4
def run(sec,lo,hi):
    s=S.script(smf,tail=0); lines,t=['writes 0'],0
    for l in s.lines:
        if l.startswith('wait '):
            n=min(int(l.split()[1]),int(sec*32000)-t)
            if n<=0: break
            lines.append(f'wait {n}'); t+=n; continue
        lines.append(l)
    env=dict(os.environ,XPTRACE_WRITEPC=f'{lo&0x0fffffff:x} {hi&0x0fffffff:x}')
    r=subprocess.run([X.DRIVER,B.emu_roms(img),X.WAVE,'/dev/null'],input='\n'.join(lines)+'\n',text=True,capture_output=True,env=env)
    out=[]
    for l in r.stderr.splitlines():
        p=l.split()
        if len(p)>=6 and p[0]=='W' and int(p[5],16)==0x21f65e: out.append((int(p[1]),int(p[2],16)))
    return out
first=run(2,top-0x130,top)
a=collections.Counter(x for _,x in first).most_common(1)[0][0]
ts=[t for t,x in run(sec,a,a+4) if x==a]
import numpy as np
d=np.diff(ts)/32.0
print(f'巡回 {len(ts)} 回  間隔 ms: 中央値 {np.median(d):.1f}  90 % {np.percentile(d,90):.1f}  最大 {d.max():.1f}')
