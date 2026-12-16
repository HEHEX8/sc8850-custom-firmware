# 合成の試験の塊 (2〜4 回目) の区間だけ profile 2 を取り、タスク・関数ごとの時間を出す。使い方: bprof.py IMAGE.bin OUT.json [steal|free]
import sys,os,subprocess,tempfile,collections,json
sys.path.insert(0,'tools'); import toolpath
import sc8850_burstbench as BB, sc8850_bench as B, xp_probe as X, sc8850_load as LD
mode=sys.argv[3] if len(sys.argv)>3 else 'steal'
lines,probes=BB.script(32,5,mode,int(os.environ.get('PROG','48')),2,float(os.environ.get('GAP','0.5')))
win=[(p,p+int(float(os.environ.get('WIN','0.12'))*32000)) for p in probes[1:4]]
marks=sorted([(a,'profile 2 23') for a,b in win]+[(b,'profile 0') for a,b in win])
out=[];t=0
for l in lines:
    if l.startswith('wait '):
        n=int(l.split()[1])
        while marks and t<=marks[0][0]<=t+n:
            m,c=marks.pop(0); out+=[f'wait {m-t}',c]; n-=m-t; t=m
        out.append(f'wait {n}'); t+=n
    else: out.append(l)
roms=B.emu_roms(sys.argv[1]); tr=tempfile.mktemp()
subprocess.run([X.DRIVER,roms,X.WAVE,tr],input='\n'.join(out)+'\n',text=True,capture_output=True)
TASKS=[('USB0',0x107f000,0x107f200),('ASGN',0x107f200,0x107f400),('SCRX',0x107f400,0x107f600),('PRON',0xfffff9a4,0xfffffac4),('SERV',0xfffffac4,0xfffffbf4),
       ('ASGNi',0xfffff7c8,0xfffff9a4),('USB0i',0xfffff374,0xfffff524),('SCRXi',0xfffff6d8,0xfffff88c)]
def task(sp):
    for n,lo,hi in TASKS:
        if lo<sp<=hi: return n
    return 'other'
per=collections.Counter(); fn=collections.Counter(); cal=collections.Counter(); pch=collections.Counter()
for l in open(tr):
    if l.startswith('QT '):
        p=l.split(); pc,sp=int(p[2],16),int(p[4],16); tk=task(sp); per[tk]+=1
        f=LD.func_of(pc); fn[(tk,f'{f:06x}' if f is not None else f'pc{pc:x}')]+=1
        if os.environ.get('PCHIST') and int(os.environ['PCHIST'].split('-')[0],16)<=pc<int(os.environ['PCHIST'].split('-')[1],16): pch[pc]+=1
        pr=int(p[3],16); g=LD.func_of(pr); cal[(tk,f'{f:06x}' if f is not None else f'pc{pc:x}',f'{g:06x}' if g is not None else f'pc{pr:x}')]+=1
ms=lambda n: n*23/28224
json.dump({'tasks':{k:ms(v) for k,v in per.items()},'funcs':{f'{a}:{b}':ms(v) for (a,b),v in fn.items()},'calls':{f'{a}:{b}<{c}':ms(v) for (a,b,c),v in cal.items()}},open(sys.argv[2],'w'))
print(' '.join(f'{k} {ms(v):.1f}' for k,v in per.most_common()))
if pch: json.dump({f'{k:x}':ms(v) for k,v in pch.items()},open(sys.argv[2]+'.pc.json','w'))
