"""ずらしの調べ: 空き語を z から p (< z) へ移し、[p, z-1] を 1 枠ずつ下げる。命令の順は変わらないので、
壊れうるのは位置に依る意味だけ: アキュムレーターの読みの遅れ (src A/B = t-3 より後の A)、imm50 (prevMem)、
跳びの遅延スロット (delay slot) / 跳び先、ERAM の窓 (桁は語と一緒に動く。窓は p や z をまたいではならない)、
パラメーターの枠 (ファームが番地で書く) は動かしてはならない。静的な規則と lsp_sim の完全一致を比べる。"""
import sys, random, time
sys.path.insert(0,'tools'); import toolpath; sys.path.insert(0,'tools/custom'); sys.path.insert(0,'tools/dsp')
import lsp_blockfix as B
from lsp_sim import Lsp, decode
n=int(sys.argv[1]); NT=int(sys.argv[2]) if len(sys.argv)>2 else 300
nn,name,w=[p for p in B.programs() if p[0]==n][0]
img=[0]*(B.LAST+1); img[B.BASE:B.BASE+len(w)]=w
prot=B.protected(n); fw=B.framework()
ins=Lsp(img+[0]*(384-len(img))).ins
zero=lambda x:(x&0xf8ffff)==0
acc=[pc for pc,o in enumerate(ins) if o.eread or o.ewrite]
wins=[(pc-(12 if ins[pc].eread else 8)-1, pc) for pc in acc]   # -1: 書き始めが 1 つ前にあることがある
def wA(o,a): return o.op is not None and o.writes and (o.accB==(a=='B'))
def srcs(o): return o.src if o.src in ('A','B') else ('A' if o.src=='R' else None)
def static_ok(p,z):
    if not zero(img[z]) or z in prot: return 'z'
    seg=range(p,z)
    if any(k in prot for k in seg) and not IGNP: return 'param'
    for a,b in wins:                      # 窓 [a,b] は、動かす区間にまるごと入るか、まるごと外にあるか
        inside=[p<=k<z for k in range(a,b+1)]
        if any(inside) and not all(inside): return 'eram'
    for k in range(max(p-1,B.BASE),z):
        o=ins[k]
        if o.op=='sp' and o.slot in (0x0d,0x0e,0x0f): return 'jump'
    if any(o.jump for o in ins) : pass
    # p の imm50 は、その前の語の prevMem を読む
    o=ins[p]
    if o.op=='sp' and o.imm50: return 'imm50'
    # アキュムレーターの遅れ: 2 つの継ぎ目の近くで読むもの
    new=[None]*len(img); 
    for k in range(len(img)): new[k]=img[k]
    new[p:z+1]=[img[z] & 0x070000 | 0]+img[p:z]       # (動かした 0 の桁は無視: どの窓の外にもある)
    for lay,pos in ((img,None),):
        pass
    def lastw(L, r, a):                 # r-3 から後ろへたどり、r-3 以下でアキュムレーター a を書く最後の語の番号
        I=[decode(x&0xffffff) for x in L[max(0,r-40):r-2]]
        for j in range(len(I)-1,-1,-1):
            if wA(I[j],a): return L[max(0,r-40)+j], max(0,r-40)+j
        return None
    # 古い番号 -> 新しい番号
    m=lambda k: k+1 if p<=k<z else k
    for r in list(range(p,p+4))+list(range(z+1,z+5)):
        if r>=len(img): continue
        o=ins[r]; s=srcs(o) if o.op else None
        if s is None: continue
        a=lastw(img,r,s); b=lastw(new,m(r),s)
        ai=None if a is None else m(a[1]); bi=None if b is None else b[1]
        if ai!=bi: return 'acc'
    return 'ok', new
import os; IGNP=os.environ.get('IGNP')
random.seed(2)
sig=[random.randint(-3000000,3000000) if i<900 else 0 for i in range(1800)]
ER=[random.randint(-8000,8000) for _ in range(0x10000)]; RG=[random.randint(-3000000,3000000) for _ in range(128)]
def run(p):
    L=Lsp(B.full(p[B.BASE:], fw)); L.eram=list(ER); L.ring=list(RG); return [L.step(x,x//3) for x in sig]
ref=run(img)
free=[z for z in range(B.BASE,B.LAST+1) if zero(img[z]) and z not in prot]
pairs=[(p,z) for z in free for p in range(max(B.BASE,z-24),z) if not zero(img[p])]
random.shuffle(pairs)
stat={}; conf={'ok_eq':0,'ok_ne':0,'ng_eq':0,'ng_ne':0}; t0=time.time()
for p,z in pairs[:NT]:
    r=static_ok(p,z); key=r if isinstance(r,str) else 'ok'; stat[key]=stat.get(key,0)+1
    new=r[1] if key=='ok' else (img[:p]+[0]+img[p:z]+img[z+1:])
    eq= run(new)==ref
    conf[('ok_' if key=='ok' else 'ng_')+('eq' if eq else 'ne')]+=1
    if key=='ok' and not eq: print('静的には可だが結果が違う', hex(p), hex(z))
    if key=='acc' and eq: print('acc で却下したが結果は同じ', hex(p), hex(z))
print(name, '試した数', min(NT,len(pairs)), '/', len(pairs), stat, conf, '%.0fs'%(time.time()-t0))
