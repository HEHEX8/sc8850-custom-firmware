# 曲を流して profile 2 の標本の r15 から、タスクごとの最も深い SP を、割り込みなし (imask 0) と割り込み中 (imask > 0) で分ける
import sys,os,subprocess,tempfile,collections
sys.path.insert(0,'tools'); import toolpath
import smf_to_xptrace as S, sc8850_bench as B, xp_probe as X
img,smf,sec=sys.argv[1],sys.argv[2],float(sys.argv[3])
s=S.script(smf,tail=0); lines,t=['profile 2 389'],0
for l in s.lines:
    if l.startswith('wait '):
        n=min(int(l.split()[1]),int(sec*32000)-t)
        if n<=0: break
        lines.append(f'wait {n}'); t+=n; continue
    lines.append(l)
lines.append('profile 0')
tr=tempfile.mktemp()
subprocess.run([X.DRIVER,B.emu_roms(img),X.WAVE,tr],input='\n'.join(['writes 0']+lines)+'\n',text=True,capture_output=True)
T=[('ASGN',0xfffff810,0xfffff9a4),('PRON',0xfffff9a4,0xfffffac4),('SERV',0xfffffac4,0xfffffbf4)]
mn={}
for l in open(tr):
    if not l.startswith('QT '): continue
    p=l.split(); sp=int(p[4],16); im=int(p[5])
    for n,lo,hi in T:
        if lo<sp<=hi:
            k=(n,'割り込み中' if im else 'ふつう'); mn[k]=min(mn.get(k,hi),sp)
for (n,lo,hi) in T:
    a=mn.get((n,'ふつう')); b=mn.get((n,'割り込み中'))
    print(f'{n}: ふつうの最深 {hi-a if a else 0} B, 割り込み中の最深 {hi-b if b else 0} B (枠 {hi-lo} B)')
