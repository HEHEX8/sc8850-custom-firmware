# 組み合わせの像を作り、塊・和音・曲・SERV の巡回を測る
import os,subprocess,sys,itertools,json,re,concurrent.futures as CF
S=sys.argv[1]; R='~/Documents/Claude/SC8850_Analysis'; PY=R+'/local/venv/bin/python'
LAY={'A':{'SR_NO_DA0':'1'},'B':{},'C':{'SR_NO_DA0':'1','SR_P70C4':'1','SF_CODE_END_MAX':'0xfffff848'},
     'D':{'SR_NO_DA0':'1','SR_NO_P716C':'1','SR_NO_RING8':'1'}}
cfgs={}
for l,sk in itertools.product('ABCD',(1,0)):
    e=dict(LAY[l]); 
    if not sk: e['MODS_NO_SLOTSKIP']='1'
    cfgs[f'{l}{"s" if sk else "n"}']=e
def build(n):
    d=f'{S}/{n}'
    if not os.path.exists(f'{d}/R01678145_custom_b0103.bin'):
        r=subprocess.run([PY,'tools/custom/sc8850_build_custom.py',d,'--build','103','--splash','local/firmware/splash/splash_user2.png','--splash-ms','2000','--lsp'],cwd=R,env=dict(os.environ,**cfgs[n]),capture_output=True,text=True)
        if r.returncode: return n,r.stderr[-800:]
    return n,'ok'
with CF.ThreadPoolExecutor(8) as ex:
    for n,r in ex.map(build,cfgs): print(n,r,flush=True)
jobs=[]
for n in cfgs:
    img=f'{S}/{n}/R01678145_custom_b0103.bin'
    for m,k,p,g in (('free',8,0,2),('free',32,0,2),('steal',32,48,0.5),('steal',60,48,0.5),('free',32,48,0.5)):
        jobs.append((n,f'{m}{k}p{p}',[PY,'tools/firmware/sc8850_burstbench.py','--image',img,'--mode',m,'--n',str(k),'--prog',str(p),'--gap',str(g)]))
    for sn,f in (('demo','local/hwtest/SC8850_64CH_DEMO.mid'),('ba','local/songs/BadApple_SC-8850_v3.mid')):
        jobs.append((n,sn,[PY,'tools/firmware/sc8850_latency.py',f,'--image',img,'--every','0.1','--to','60']))
def run(j):
    n,t,c=j; o=f'{S}/{n}_{t}.txt'
    if not os.path.exists(o) or os.path.getsize(o)==0:
        r=subprocess.run(c,cwd=R,capture_output=True,text=True); open(o,'w').write(r.stdout+r.stderr)
    return o
with CF.ThreadPoolExecutor(9) as ex: list(ex.map(run,jobs))
res={}
for n,t,c in jobs:
    s=open(f'{S}/{n}_{t}.txt').read()
    if t in ('demo','ba'):
        m=re.search(r'median ([\d.]+), 90% ([\d.]+), 99% ([\d.]+)',s); v=re.search(r'SERV passes (\d+): interval ms median ([\d.]+), 90% ([\d.]+)',s)
        res.setdefault(n,{})[t]=[float(x) for x in m.groups()]; res[n][t+'_serv']=[float(v.group(2)),float(v.group(3)),int(v.group(1))]
    else:
        m=re.search(r'中央値 ([\d.]+)',s); res.setdefault(n,{})[t]=float(m.group(1))
json.dump(res,open(f'{S}/res.json','w'),ensure_ascii=False,indent=1)
print(json.dumps(res,ensure_ascii=False))
