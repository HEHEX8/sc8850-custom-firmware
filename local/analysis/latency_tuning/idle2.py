# 何もしていないときの目印 (latency.py の --idle と同じ並び) の k 番目の前後 6 ms を 0.1 ms ごと (タスク + 割り込みマスク)
import sys,os,subprocess,tempfile,collections
sys.path.insert(0,'tools'); import toolpath
import sc8850_latency as L, sc8850_bench as B, xp_probe as X
img,k=sys.argv[1],int(sys.argv[2]); SR=32000
lines,probes=L.merge([f'wait {int(8*SR)}'],0.2503)
t0=probes[k]-int(0.0005*SR); t1=probes[k]+int(0.006*SR)
out=[];t=0;st=0
for l in lines:
    if l.startswith('wait '):
        n=int(l.split()[1])
        if st==0 and t+n>=t0: out+=[f'wait {t0-t}','profile 2 23']; n-=t0-t; t=t0; st=1
        if st==1 and t+n>=t1: out+=[f'wait {t1-t}','profile 0']; n-=t1-t; t=t1; st=2
        out.append(f'wait {n}'); t+=n
    else: out.append(l)
tr=tempfile.mktemp()
subprocess.run([X.DRIVER,B.emu_roms(img),X.WAVE,tr],input='\n'.join(out)+'\n',text=True,capture_output=True)
T=[('USB0',0x107f000,0x107f200),('SCRX',0x107f400,0x107f600),('ASGN',0xfffff810,0xfffff9a4),('PRON',0xfffff9a4,0xfffffac4),('SERV',0xfffffac4,0xfffffbf4),('MAIN',0x10507fc,0x1050bfc),('idle',0x10513fc,0x10517fc)]
import sc8850_load as LD
rows=[l.split() for l in open(tr) if l.startswith('QT ')]
s0=int(rows[0][1]); bk=collections.defaultdict(collections.Counter); fn=collections.defaultdict(collections.Counter)
for r in rows:
    sp=int(r[4],16); tk=next((n for n,lo,hi in T if lo<sp<=hi),'oth')
    b=int((int(r[1])-s0)/28224*10); bk[b][tk+'_I'+r[5]]+=1
    f=LD.func_of(int(r[2],16)); fn[b][f'{f:x}' if f is not None else r[2]]+=1
for b in sorted(bk):
    print(f'{b*0.1-0.5:5.1f} ms '+' '.join(f'{n}:{v}' for n,v in bk[b].most_common(2))+'   '+' '.join(f for f,_ in fn[b].most_common(2)))
