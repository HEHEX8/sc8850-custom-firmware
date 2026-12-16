# 使い方: efct_tl.py PROGRAM.bin T0 T1 OUT : T0〜T1 の EFCT タスクの PC の標本を時刻つきで書き出す
import sys,os,subprocess,tempfile,collections
sys.path.insert(0,'tools'); import toolpath
import xp_probe as X, smf_to_xptrace as S
prog,t0,t1,outp=sys.argv[1],float(sys.argv[2]),float(sys.argv[3]),sys.argv[4]
smf=os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])),'jks_main.mid')
s=S.script(smf,tail=0); SR=32000; a,b=int(t0*SR),int(t1*SR)
out,t,on=[],0,False
for l in s.lines:
    if l.startswith('wait '):
        n=int(l.split()[1])
        if not on and t+n>=a:
            out+= [f'wait {a-t}','profile 2 97 10513fc 10517fc']; n-=a-t; t=a; on=True
        if on and t+n>=b:
            out+= [f'wait {b-t}','profile 0']; break
        out.append(f'wait {n}'); t+=n; continue
    out.append(l)
d=tempfile.mkdtemp(); roms=os.path.join(d,'roms'); os.makedirs(roms)
for f in os.listdir(X.ROMS):
    if f!='sc8850_program.bin': os.symlink(os.path.join(X.ROMS,f),os.path.join(roms,f))
open(os.path.join(roms,'sc8850_program.bin'),'wb').write(open(prog,'rb').read())
tr=os.path.join(d,'t')
subprocess.run([X.DRIVER,roms,X.WAVE,tr],input='\n'.join(['writes 0']+out)+'\n',text=True,check=True,capture_output=True)
with open(outp,'w') as o:
    for line in open(tr):
        if line.startswith('QT '):
            p=line.split(); sp=int(p[4],16)
            if 0x1050ffc<sp<=0x10513fc: o.write(line)
print('done')
