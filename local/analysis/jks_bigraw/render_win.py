# 使い方: render_win.py PROGRAM.bin OUT.npy 窓の始め 窓の終わり : 窓の間だけ ch2 以外のノート・オンを捨てる
import sys,os,subprocess,tempfile
sys.path.insert(0,'tools'); import toolpath
import numpy as np
import xp_probe as X, smf_to_xptrace as S
prog,out,w0,w1=sys.argv[1],sys.argv[2],float(sys.argv[3]),float(sys.argv[4]); end=195
s=S.script(os.path.join(os.path.dirname(out),'jks_main.mid'),tail=0)
lines,t=[],0
for l in s.lines:
    if l.startswith('wait '):
        n=min(int(l.split()[1]),int(end*32000)-t)
        if n<=0: break
        lines.append(f'wait {n}'); t+=n; continue
    tk=l.split()
    if tk[0] in('midi','midip'):
        bs=tk[1:] if tk[0]=='midi' else tk[2:]; st=int(bs[0],16)
        if 0x90<=st<0xa0 and (st&15)!=1 and int(bs[2],16)>0 and w0*32000<=t<=w1*32000: continue
    lines.append(l)
d=tempfile.mkdtemp(); roms=os.path.join(d,'roms'); os.makedirs(roms)
for f in os.listdir(X.ROMS):
    if f!='sc8850_program.bin': os.symlink(os.path.join(X.ROMS,f),os.path.join(roms,f))
open(os.path.join(roms,'sc8850_program.bin'),'wb').write(open(prog,'rb').read())
raw=os.path.join(d,'a.raw')
subprocess.run([X.DRIVER,roms,X.WAVE,os.path.join(d,'t'),raw],input='\n'.join(lines)+'\n',text=True,check=True,capture_output=True)
np.save(out,np.fromfile(raw,np.float32).reshape(-1,2)); print(out)
