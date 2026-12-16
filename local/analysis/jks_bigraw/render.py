# 使い方: render.py PROGRAM.bin OUT.wav END_SEC [solo]
# solo: ch2 以外のノート・オンを捨てる (設定類は残す)
import sys,os,subprocess,tempfile,struct
sys.path.insert(0,'tools'); import toolpath
import numpy as np
import xp_probe as X, smf_to_xptrace as S
prog,out,end=sys.argv[1],sys.argv[2],float(sys.argv[3]); solo=len(sys.argv)>4
smf=sys.argv[5] if len(sys.argv)>5 else os.path.join(os.path.dirname(out),'jks_main.mid')
s=S.script(smf,tail=0)
lines,t=[],0
for l in s.lines:
    if l.startswith('wait '):
        n=int(l.split()[1]); n=min(n,int(end*32000)-t)
        if n<=0: break
        lines.append(f'wait {n}'); t+=n; continue
    if solo and (l.startswith('midi ') or l.startswith('midip ')):
        b=l.split()[-3:] if l.startswith('midi ') else None
        toks=l.split(); bs=toks[1:] if toks[0]=='midi' else toks[2:]
        st=int(bs[0],16)
        if 0x80<=st<0xa0 and (((st&15)!=1) if sys.argv[4]=="solo" else ((st&15)==1)): continue
    lines.append(l)
d=tempfile.mkdtemp(); roms=os.path.join(d,'roms'); os.makedirs(roms)
for f in os.listdir(X.ROMS):
    if f!='sc8850_program.bin': os.symlink(os.path.join(X.ROMS,f),os.path.join(roms,f))
open(os.path.join(roms,'sc8850_program.bin'),'wb').write(open(prog,'rb').read())
raw=os.path.join(d,'a.raw')
subprocess.run([X.DRIVER,roms,X.WAVE,os.path.join(d,'t'),raw],input='\n'.join(lines)+'\n',text=True,check=True,capture_output=True)
a=np.fromfile(raw,np.float32).reshape(-1,2)
np.save(out.replace('.wav','.npy'),a)
v=(np.clip(a,-1,1)*32767).astype('<i2'); data=v.tobytes()
with open(out,'wb') as f:
    f.write(b'RIFF'+struct.pack('<I',36+len(data))+b'WAVE'+struct.pack('<4sIHHIIHH',b'fmt ',16,1,2,32000,128000,4,16)+b'data'+struct.pack('<I',len(data))+data)
print(out,len(a)/32000)
