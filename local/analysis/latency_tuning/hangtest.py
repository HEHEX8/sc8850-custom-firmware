# 曲を SEC 秒流してから GS の RQ1 (マスター・ボリューム) を送り、返事が来るか (固まっていないか) を見る。使い方: hangtest.py IMAGE SMF SEC
import sys,os,subprocess,tempfile
sys.path.insert(0,'tools'); import toolpath
import smf_to_xptrace as S, sc8850_bench as B, xp_probe as X
img,smf,sec=sys.argv[1],sys.argv[2],float(sys.argv[3])
s=S.script(smf,tail=0); lines,t=[],0
for l in s.lines:
    if l.startswith('wait '):
        n=min(int(l.split()[1]),int(sec*32000)-t)
        if n<=0: break
        lines.append(f'wait {n}'); t+=n; continue
    lines.append(l)
lines+=['midiout','wait 1280000','midip 0 f0 41 10 42 11 40 00 04 00 00 01 3b f7','wait 160000','midiout']
d=tempfile.mkdtemp(); tr=os.path.join(d,'t')
subprocess.run([X.DRIVER,B.emu_roms(img),X.WAVE,tr],input='\n'.join(['writes 0']+lines)+'\n',text=True,capture_output=True)
rep=[l for l in open(tr) if l.startswith(('MU','MO')) and 'f0 41 10 42 12 40 00 04' in l.lower()]
print(os.path.basename(img), '返事あり' if rep else '返事なし (固まった疑い)')
