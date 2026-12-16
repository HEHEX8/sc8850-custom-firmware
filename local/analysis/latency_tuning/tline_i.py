# 曲の区間のタスクの時系列 (2 ms ごと)。使い方: tline.py IMAGE SMF T0 T1
import sys,os,subprocess,tempfile,collections
sys.path.insert(0,'tools'); import toolpath
import smf_to_xptrace as S, sc8850_bench as B, xp_probe as X, sc8850_latency as LT
img,smf,t0,t1=sys.argv[1],sys.argv[2],float(sys.argv[3]),float(sys.argv[4])
LT.PROBE_PORT,LT.PROBE_CH=3,14
song=S.script(smf,tail=0.5).lines[1:]
lines,probes=LT.merge(song,0.1,t1+0.3)
out=[];t=0;a,b=int(t0*32000),int(t1*32000);st=0
for l in lines:
    if l.startswith('wait '):
        n=int(l.split()[1])
        if st==0 and t+n>=a: out+=[f'wait {a-t}','profile 2 47']; n-=a-t; t=a; st=1
        if st==1 and t+n>=b: out+=[f'wait {b-t}','profile 0']; n-=b-t; t=b; st=2
        out.append(f'wait {n}'); t+=n
    else: out.append(l)
tr=tempfile.mktemp()
subprocess.run([X.DRIVER,B.emu_roms(img),X.WAVE,tr],input='\n'.join(out)+'\n',text=True,capture_output=True)
T=[('USB0',0x107f000,0x107f200),('SCRX',0x107f400,0x107f600),('ASGN',0xfffff810,0xfffff9a4),('PRON',0xfffff9a4,0xfffffac4),('SERV',0xfffffac4,0xfffffbf4),('MAIN',0x10507fc,0x1050bfc),('idle',0x10513fc,0x10517fc)]
rows=[l.split() for l in open(tr) if l.startswith('QT ')]
s0=int(rows[0][1]); bk=collections.defaultdict(collections.Counter)
for r in rows:
    sp=int(r[4],16); tk=next((n for n,lo,hi in T if lo<sp<=hi),'oth')
    bk[int((int(r[1])-s0)/28224/4)][tk+'_I'+r[5]]+=1
for k in sorted(bk):
    c=bk[k]; tot=sum(c.values())
    print(f'{t0*1000+4*k:8.0f} ms '+' '.join(f'{n}:{100*v//tot}' for n,v in c.most_common(4)))
