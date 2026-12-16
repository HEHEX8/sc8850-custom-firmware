import subprocess,sys,os,concurrent.futures as CF
S=sys.argv[1]; R='~/Documents/Claude/SC8850_Analysis'; PY=R+'/local/venv/bin/python'
img=f'{S}/Cs/R01678145_custom_b0103.bin'
songs=[l.strip() for l in open(f'{S}/songs.txt') if l.strip()]
env=dict(os.environ,TOPS='fffff9b4,fffffad4',ASGN_LO='fffff844')
def one(f):
    r=subprocess.run([PY,'local/analysis/latency_tuning/stackdepth3.py',img,f,'60'],cwd=R,env=env,capture_output=True,text=True)
    u={l.split()[0]:int(l.split('使った ')[1].split()[0]) for l in r.stdout.splitlines() if '使った' in l}
    return f"ASGNi {u.get('ASGNi')} PRON {u.get('PRON')} SERV {u.get('SERV')}  | {os.path.basename(f)}"
def lat(a):
    img,f,o=a
    r=subprocess.run([PY,'tools/firmware/sc8850_latency.py',f,'--image',img,'--every','0.1','--to','60'],cwd=R,capture_output=True,text=True); open(o,'w').write(r.stdout+r.stderr)
with CF.ThreadPoolExecutor(9) as ex:
    fs=[ex.submit(lat,(R+'/local/rom/stock/sc8850_program.bin',R+'/'+f,f'{S}/stock_{n}.txt')) for n,f in (('demo','local/hwtest/SC8850_64CH_DEMO.mid'),('ba','local/songs/BadApple_SC-8850_v3.mid'))]
    out=list(ex.map(one,songs))
    [x.result() for x in fs]
open(f'{S}/stack_Cs.txt','w').write('\n'.join(out)+'\n')
