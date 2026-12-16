"""scattered DC-blocker correction search (round 89): T = R[y] at g; V = 2 at f1; V += R[s] at f2; jmp.nonneg T at J ->
dest; R[s] <- V at S (skipped when taken). Any zero word may hold a word (its ERAM address digit kept); only skipped words
must lie outside ERAM windows. The accumulators only need to be unwritten by the program between the load and the use.
Final judge: the Python model vs stock + ideal correction, exact equality.   usage: fixsearch2.py PROG Y S FROM [LOOKBACK]"""
import sys, random, time
sys.path.insert(0,'tools'); import toolpath; sys.path.insert(0,'tools/custom'); sys.path.insert(0,'tools/dsp')
import lsp_blockfix as B
from lsp_sim import Lsp
import os
n=int(sys.argv[1]); yc=int(sys.argv[2],16); sc=int(sys.argv[3],16); lo=int(sys.argv[4],16); LB=int(sys.argv[5]) if len(sys.argv)>5 else 40
PRE=os.environ.get('PRE')          # "y,s,T,V,g,f1,f2,J,S,dest" (hex): a correction already placed, its oracle in the reference
nn,name,w=[p for p in B.programs() if p[0]==n][0]
img=[0]*(B.LAST+1); img[B.BASE:B.BASE+len(w)]=w
prot=B.protected(n); acc=B.eram_accesses(img)
win=set(k for a in acc for k in range(a-13,a+1))
zero=lambda x: (x & 0xf8ffff)==0
free=[pc for pc in range(lo, B.LAST+1) if zero(img[pc]) and pc not in prot]; fs=set(free)
skipok=set(pc for pc in free if pc not in win)
fw=B.framework()
dig=lambda pc: img[pc] & 0x070000
def place(p, yc_, sc_, T,V,g,f1,f2,J,S,dest):
    if g is not None: p[g]=dig(g)|(0x20|(0x40 if T=='B' else 0))<<16 | ((0x80|yc_)<<8) | 0x20
    p[f1]=dig(f1)|(0x20|(0x40 if V=='B' else 0))<<16 | (0x01<<8) | 0x02
    p[f2]=dig(f2)|((0x40 if V=='B' else 0))<<16 | ((0x80|sc_)<<8) | 0x20
    p[J]=dig(J)|(0xd06e00 if T=='B' else 0xc86e00) | ((dest+0x80)//2)
    p[S]=dig(S)|((0x10 if V=='B' else 0x08)<<16) | (sc_<<8)
    return p
pre=None
if PRE:
    f=PRE.split(','); pre=(int(f[0],16), int(f[1],16), f[2], f[3]) + tuple(int(x,16) for x in f[4:])
    img=place(list(img), *pre)
    free=[pc for pc in range(lo, B.LAST+1) if zero(img[pc]) and pc not in prot]; fs=set(free)
    skipok=set(pc for pc in free if pc not in win)
def writes(x, a):                      # does the program word write accumulator a (A/B)?
    if zero(x): return False
    d=__import__('lsp_sim').decode(x & 0xffffff)
    if d.op=='sp': return bool(d.writes or d.slot in (0x0d,0x0e,0x0f)) and (d.accB==(a=='B'))
    return d.writes and (d.accB==(a=='B'))
def mk(T,V,g,f1,f2,J,S,dest):
    return place(list(img), yc, sc, T,V,g,f1,f2,J,S,dest)
cands=[]
for S in free:
    if S not in skipok: continue
    for J in free:
        if not (J+2 <= S <= J+3): continue
        if any(k not in skipok for k in range(J+2, S)): continue
        if (S+1)%2==0: dest=S+1
        elif (S+2) in skipok: dest=S+2
        else: continue
        if dest>0x17e: continue
        for V in ('A','B'):
            T='B' if V=='A' else 'A'
            for f2 in free:
                if not (S-3-LB <= f2 <= S-3) or f2 in (J, J+1): continue
                if any(writes(img[k],V) for k in range(f2+1, S-2)): continue
                for f1 in free:
                    if not (f2-LB <= f1 < f2) or f1 in (J,J+1): continue
                    if any(writes(img[k],V) for k in range(f1+1, f2)): continue
                    for g in free + [None]:
                        if g is None:
                            cands.append((T,V,None,f1,f2,J,S,dest)); continue      # the program may already hold the test value
                        if not (J-3-LB <= g <= J-3) or g in (f1,f2): continue
                        if any(writes(img[k],T) for k in range(g+1, J-2)): continue
                        cands.append((T,V,g,f1,f2,J,S,dest))
print('candidates', len(cands)); sys.stdout.flush()
random.seed(1)
sig=[random.randint(-3000000,3000000) if i<1200 else 0 for i in range(2400)]
def run(p, oracle):
    L=Lsp(B.full(p[B.BASE:], fw)); out=[]
    for x in sig:
        out.append(L.step(x, x//3))
        if oracle and L.rr(yc+1) < 0: L.wr(sc+1, L.rr(sc+1)+2)
        if oracle and pre and L.rr(pre[0]+1) < 0: L.wr(pre[1]+1, L.rr(pre[1]+1)+2)
    return out, [L.rr(m) for m in range(128)]
ref=run(img, True)
MAXF=int(os.environ.get('MAXFOUND','6'))      # MAXFOUND=0: every match (a list to pair two corrections from)
def test(c):
    return c if run(mk(*c), False)==ref else None
found=[]
t0=time.time()

with __import__('multiprocessing').get_context('fork').Pool(int(os.environ.get('JOBS','8'))) as pool:
    for i,c in enumerate(pool.imap(test, cands, 8)):
        if c:
            found.append(c); print('OK  %s %s g=%s f1=%x f2=%x J=%x S=%x dest=%x'%(c[0],c[1],'-' if c[2] is None else '%x'%c[2],*c[3:])); sys.stdout.flush()
            if MAXF and len(found)>=MAXF: pool.terminate(); break
print('found', len(found), 'of', i+1, 'tried in', round(time.time()-t0), 's')
