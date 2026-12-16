# 使い方: pause.py PROGRAM.bin SMF STOP_SEC OUT.npy [TAIL] : STOP まで流し、全チャンネルに CC120 / 123 を送って TAIL 秒
import sys,os,subprocess,tempfile
sys.path.insert(0,'tools'); import toolpath
import numpy as np
import xp_probe as X, smf_to_xptrace as S
prog,smf,stop,out=sys.argv[1],sys.argv[2],float(sys.argv[3]),sys.argv[4]; tail=float(sys.argv[5]) if len(sys.argv)>5 else 10
s=S.script(smf,tail=0); lines,t=[],0
for l in s.lines:
    if l.startswith('wait '):
        n=min(int(l.split()[1]),int(stop*32000)-t)
        if n<=0: break
        lines.append(f'wait {n}'); t+=n; continue
    lines.append(l)
for c in range(16): lines += [f'midi {0xb0|c:02x} 78 00', f'midi {0xb0|c:02x} 7b 00']
lines.append(f'wait {int(tail*32000)}')
d=tempfile.mkdtemp(); roms=os.path.join(d,'roms'); os.makedirs(roms)
for f in os.listdir(X.ROMS):
    if f!='sc8850_program.bin': os.symlink(os.path.join(X.ROMS,f),os.path.join(roms,f))
open(os.path.join(roms,'sc8850_program.bin'),'wb').write(open(prog,'rb').read())
raw=os.path.join(d,'a.raw')
subprocess.run([X.DRIVER,roms,X.WAVE,os.path.join(d,'t'),raw],input='\n'.join(lines)+'\n',text=True,check=True,capture_output=True)
a=np.fromfile(raw,np.float32).reshape(-1,2); np.save(out,a[-int(tail*32000):]); print(out)
