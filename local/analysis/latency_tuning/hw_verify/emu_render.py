# 使い方: rcmp.py DRIVER PROGRAM.bin SMF END_SEC OUT.npy — SMF を END_SEC まで描画して音を npy に、トレースの行数も出す
import sys,os,subprocess,tempfile
sys.path.insert(0,'tools'); import toolpath
import numpy as np
import xp_probe as X, smf_to_xptrace as S
drv,prog,smf,end,out=sys.argv[1],sys.argv[2],sys.argv[3],float(sys.argv[4]),sys.argv[5]
s=S.script(smf,tail=0); lines,t=['writes 1'],0
for l in s.lines:
    if l.startswith('wait '):
        n=min(int(l.split()[1]),int(end*32000)-t)
        if n<=0: break
        lines.append(f'wait {n}'); t+=n; continue
    if l.startswith('midi ') and os.environ.get('USB'): l='midip 0 '+l[5:]
    lines.append(l)
# SPREAD=k: 同じ時刻に並んだ USB の MIDI を、1 ms (32 標本) に k 個ずつに分けて入れる (USB のフレームの真似)
k=int(os.environ.get('SPREAD','0'))
if k:
    sp,run=[],0
    for l in lines:
        if l.startswith('wait '):
            run=0; sp.append(l); continue
        if l.startswith('midip '):
            if run and run%k==0: sp.append("wait 32")
            run+=1
        sp.append(l)
    lines=sp
lines.append('midiout')
d=tempfile.mkdtemp(); roms=os.path.join(d,'roms'); os.makedirs(roms)
for f in os.listdir(X.ROMS):
    if f!='sc8850_program.bin': os.symlink(os.path.join(X.ROMS,f),os.path.join(roms,f))
open(os.path.join(roms,'sc8850_program.bin'),'wb').write(open(prog,'rb').read())
raw=os.path.join(d,'a.raw'); tr=os.path.join(d,'t')
subprocess.run([drv,roms,X.WAVE,tr,raw],input='\n'.join(lines)+'\n',text=True,check=True,capture_output=True)
np.save(out,np.fromfile(raw,np.float32).reshape(-1,2))
import hashlib; print(out, 'トレース', sum(1 for _ in open(tr)), hashlib.md5(open(tr,'rb').read()).hexdigest()[:10])
