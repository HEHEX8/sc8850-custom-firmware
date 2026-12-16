"""stock + oracle vs a fixed image, over coefficient variants: ccvar.py PROG IMAGE(json|hand) y,s[;y,s]"""
import sys, json, random
sys.path.insert(0,'tools'); import toolpath; sys.path.insert(0,'tools/custom'); sys.path.insert(0,'tools/dsp')
import lsp_blockfix as B, lsp_relayout as R
from lsp_sim import Lsp
n=int(sys.argv[1]); fixes=[tuple(int(x,16) for x in f.split(',')) for f in sys.argv[3].split(';')]
fw=B.framework(); nn,name,w=[p for p in B.programs() if p[0]==n][0]
stock=[0]*(B.LAST+1); stock[B.BASE:B.BASE+len(w)]=w
if sys.argv[2]=='hand': new=[0]*B.BASE+list(B.HAND[n](w)); new+= [0]*(B.LAST+1-len(new))
elif sys.argv[2].startswith('pre:'):
    f=sys.argv[2][4:].split(','); pre=(int(f[0],16),int(f[1],16),f[2],f[3])+tuple(int(x,16) for x in f[4:]); new=R.place(stock,*pre)
else:
    r=json.load(open(sys.argv[2])); r=r[0] if isinstance(r,list) else r; new=[0]*B.BASE+[int(x,16) for x in r['program']]
ccs={k:v for k,v in R.param_ccs(n).items() if B.BASE<=k<=B.LAST}
rnd=random.Random(3)
variants=[('rom',{}),('max',{k:max(v) for k,v in ccs.items()}),('min',{k:min(v) for k,v in ccs.items()})]+[('rnd%d'%i,{k:rnd.choice(sorted(v)) for k,v in ccs.items()}) for i in range(3)]
random.seed(9); sig=[random.randint(-3000000,3000000) if i<1500 else 0 for i in range(3000)]
def run(img, var, oracle):
    img=list(img)
    for k,c in var.items(): img[k]=img[k]&~0xff|c
    L=Lsp(B.full(img[B.BASE:B.LAST+1],fw)); random.seed(4); L.eram=[random.randint(-8000,8000) for _ in range(0x10000)]
    out=[]
    for x in sig:
        out.append(L.step(x,x//3))
        if oracle:
            for y,s in fixes:
                if L.rr(y+1)<0: L.wr(s+1,L.rr(s+1)+2)
    return out
print(n,name,sys.argv[2].split('/')[-1][:40], ' '.join('%s:%s'%(nm, 'ok' if run(new,v,False)==run(stock,v,True) else 'DIFF') for nm,v in variants))
