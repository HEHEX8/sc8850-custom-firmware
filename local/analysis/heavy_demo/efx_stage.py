# jks_bigraw/probe_stage.py を曲を選べるようにした写し (2026-12-19)。 使い方: SMF=曲.mid efx_stage.py PROGRAM.bin full|solo T0 T1 [every_ms] : T0〜T1 の間 every ごとに段階 (0x1053c4a) と刻み (0x1053c4c) を読む
import sys,os,subprocess,tempfile
sys.path.insert(0,'tools'); import toolpath
import xp_probe as X, smf_to_xptrace as S
prog,mode,t0,t1=sys.argv[1],sys.argv[2],float(sys.argv[3]),float(sys.argv[4]); ev=float(sys.argv[5]) if len(sys.argv)>5 else 5
smf=os.environ['SMF']
s=S.script(smf,tail=0); SR=32000; step=int(ev*SR/1000); a,b=int(t0*SR),int(t1*SR)
out,t,nxt=[],0,a
for l in s.lines:
    if l.startswith('wait '):
        n=int(l.split()[1])
        while t+n>=nxt and nxt<=b:
            out+= [f'wait {nxt-t}','peek16 1053c4a','peek16 1053c4c']; n-=nxt-t; t=nxt; nxt+=step
        if t>=b: break
        out.append(f'wait {n}'); t+=n; continue
    tk=l.split()
    if mode=='solo' and tk[0] in('midi','midip'):
        bs=tk[1:] if tk[0]=='midi' else tk[2:]; st=int(bs[0],16)
        if 0x80<=st<0xa0 and (st&15)!=1: continue
    out.append(l)
d=tempfile.mkdtemp(); roms=os.path.join(d,'roms'); os.makedirs(roms)
for f in os.listdir(X.ROMS):
    if f!='sc8850_program.bin': os.symlink(os.path.join(X.ROMS,f),os.path.join(roms,f))
open(os.path.join(roms,'sc8850_program.bin'),'wb').write(open(prog,'rb').read())
p=subprocess.run([X.DRIVER,roms,X.WAVE,'/dev/null'],input='\n'.join(['writes 0']+out)+'\n',text=True,capture_output=True)
v=[int(l.split()[2],16) for l in p.stdout.splitlines() if l.startswith('K ')]
prev=None
for i in range(0,len(v)-1,2):
    cur=(v[i],v[i+1])
    if cur!=prev: print(f'{t0+i//2*ev/1000:8.3f} 段階 {cur[0]} 刻み {cur[1]}')
    prev=cur
