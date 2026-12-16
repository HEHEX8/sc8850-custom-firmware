# 曲 (と合成の試験) を流したあとの各スタックの使われ方。使い方: stackdepth.py IMAGE.bin SONG.mid SECONDS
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
d=tempfile.mkdtemp()
lines+=[f'peek16 {a:x}' for a in range(0xfffff000,0xfffffc00,2)]+[f'dumpram {d}/ram']
roms=B.emu_roms(img)
p=subprocess.run([X.DRIVER,roms,X.WAVE,'/dev/null'],input='\n'.join(['writes 0']+lines)+'\n',text=True,capture_output=True)
iram=[int(l.split()[2],16) for l in p.stdout.splitlines() if l.startswith('K ')]
ram=open(f'{d}/ram','rb').read()
def depth(name,lo,hi,get):
    # 下から見て、はじめて「最初の語と違う」語までが未使用 (埋めた値のまま)
    fill=get(lo); a=lo
    while a<hi and get(a)==fill: a+=2
    print(f'{name:5s} {lo:#x}-{hi:#x} ({hi-lo} B): 使った {hi-a} B, 余り {a-lo} B (埋めた値 {fill:#06x})')
gi=lambda a: iram[(a-0xfffff000)//2]
gd=lambda a: int.from_bytes(ram[a-0x1000000:a-0x1000000+2],'big')

at,pt=(int(x,16) for x in os.environ.get('TOPS','fffff9a4,fffffac4').split(','))   # ASGN / PRON の上端 (2026-10-21 Build 0103 から fffff9b4,fffffad4)
depth('ASGNi',int(os.environ.get('ASGN_LO','fffff7cc'),16),at,gi); depth('PRON',at+4,pt,gi); depth('SERV',pt+4,0xfffffbf4,gi)
for n,lo in (('USB0',0x107f000),('ASGN',0x107f200),('SCRX',0x107f400)):
    depth(n,lo+8,lo+0x200,gd)
