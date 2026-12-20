import sys; sys.path.insert(0,'tools'); import toolpath; sys.path.insert(0,'tools/custom'); sys.path.insert(0,'tools/dsp')
import lsp_blockfix as B
from lsp_sim import Lsp
from itertools import groupby
tot=[]
for n,name,w in B.programs():
    img=[0]*(B.LAST+1); img[B.BASE:B.BASE+len(w)]=w
    prot=B.protected(n)
    L=Lsp(img+[0]*(384-len(img)))
    acc=[pc for pc,o in enumerate(L.ins) if o.eread or o.ewrite]
    win=set()
    for pc in acc: win|=set(range(pc-12,pc+1))
    rng=range(B.BASE,B.LAST+1)
    zero=[pc for pc in rng if (img[pc]&0xf8ffff)==0]
    free=[pc for pc in zero if pc not in prot]
    nz=[pc for pc in rng if (img[pc]&0xf8ffff)!=0]
    protnz=[pc for pc in nz if pc in prot]
    runs=[len(list(g)) for k,g in groupby(rng, key=lambda p: p in set(free)) if k]
    jumps=sum(1 for o in L.ins[B.BASE:B.LAST+1] if o.op=='sp' and o.slot in (0x0d,0x0e,0x0f))
    tot.append((n,name,len(nz),len(free),len(protnz),len(acc),len(win&set(rng)),max(runs or [0]),jumps))
    if n in (43,63,62,57,60) or '-v' in sys.argv:
        print(n,name,'命令',len(nz),'空き',len(free),'パラメーターの命令',len(protnz),'eram',len(acc),'窓の枠',len(win&set(rng)),'最長の連なり',max(runs or [0]),'連なり',sorted(runs,reverse=True)[:8],'跳び',jumps)
import statistics as st
print('プログラム',len(tot),'命令の中央値',st.median(t[2] for t in tot),'空きの中央値',st.median(t[3] for t in tot),'パラメーターの命令の中央値',st.median(t[4] for t in tot),'最長の連なりの中央値',st.median(t[7] for t in tot))
print('空きの最小',min(tot,key=lambda t:t[3])[:4])
