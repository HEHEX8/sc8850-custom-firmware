# 曲を流し、SERV のタスク (スタック 0xfffffac4-0xfffffbf4) の時間を関数ごと (呼び出し元つき) にまとめる。使い方: servprof.py IMAGE SMF 秒 OUT.json
import sys,os,subprocess,tempfile,collections,json
sys.path.insert(0,'tools'); import toolpath
import smf_to_xptrace as S, sc8850_bench as B, xp_probe as X, sc8850_load as LD
img,smf,sec,out=sys.argv[1],sys.argv[2],float(sys.argv[3]),sys.argv[4]
s=S.script(smf,tail=0); lines,t=['writes 0','profile 2 41'],0
for l in s.lines:
    if l.startswith('wait '):
        n=min(int(l.split()[1]),int(sec*32000)-t)
        if n<=0: break
        lines.append(f'wait {n}'); t+=n; continue
    lines.append(l)
lines.append('profile 0')
tr=tempfile.mktemp()
subprocess.run([X.DRIVER,B.emu_roms(img),X.WAVE,tr],input='\n'.join(lines)+'\n',text=True,capture_output=True)
fn=collections.Counter(); cal=collections.Counter(); pcs=collections.Counter(); tot=collections.Counter()
for l in open(tr):
    if l.startswith('QT '):
        p=l.split(); pc,pr,sp=int(p[2],16),int(p[3],16),int(p[4],16)
        serv=0xfffffac4<sp<=0xfffffbf4
        tot['SERV' if serv else 'ほか']+=1
        if not serv: continue
        f=LD.func_of(pc); g=LD.func_of(pr)
        fk=f'{f:06x}' if f is not None else f'pc{pc:x}'; gk=f'{g:06x}' if g is not None else f'pc{pr:x}'
        fn[fk]+=1; cal[fk+'<'+gk]+=1; pcs[pc]+=1
ms=lambda n: n*41/28224
json.dump({'tot':{k:ms(v) for k,v in tot.items()},'funcs':{k:ms(v) for k,v in fn.items()},'calls':{k:ms(v) for k,v in cal.items()},'pcs':{f'{k:x}':ms(v) for k,v in pcs.items()}},open(out,'w'))
print(' '.join(f'{k} {ms(v):.0f} ms' for k,v in tot.items()))
