"""slide with ERAM address digits re-stamped by position (digits = bits 16-18, a positional layer)."""
import sys,os,random,time
n=sys.argv[1]; NT=int(sys.argv[2]); ks=[int(x,16) for x in sys.argv[3:]]
sys.argv=['x',n,'0']
src=open(os.path.join(os.path.dirname(__file__),'slide.py')).read()
pre,post=src.split('random.seed(2)')
g={'__name__':'m'}; exec(pre.replace("import os; IGNP=os.environ.get('IGNP')",""),g); g['IGNP']=''
img,prot,zero,B,ins,acc=g['img'],g['prot'],g['zero'],g['B'],g['ins'],g['acc']
D=lambda x:(x>>16)&7
W={q:range(q-13,q) for q in acc}
def slide2(p,z):
    if not zero(img[z]) or z in prot: return 'z'
    if any(k in prot for k in range(p,z)): return 'param'
    m=lambda k: k+1 if p<=k<z else k
    for k in range(max(p-1,B.BASE),z):
        o=ins[k]
        if o.op=='sp' and o.slot in (0x0d,0x0e,0x0f): return 'jump'
    if ins[p].op=='sp' and ins[p].imm50: return 'imm50'
    req={}
    for q in acc:
        for k in W[q]:
            np_=m(q)-(q-k)
            if np_ in req and req[np_]!=D(img[k]): return 'eram-conflict'
            req[np_]=D(img[k])
            if k in prot and m(q)!=q: return 'eram-param'
    new=img[:p]+[img[z]&~0x070000]+img[p:z]+img[z+1:]
    new=[ (x & ~0x070000) | (req[i]<<16 if i in req else (x & 0x070000)) for i,x in enumerate(new)]
    # an instruction-free slot whose digit is now nonzero is harmless only if it is still zero otherwise; non-window digit bits
    # on a word that is not in any window: keep them (they have no effect)
    # accumulator seams (from slide.py)
    r=g['static_ok'].__code__  # reuse the acc check by calling with eram windows disabled
    g['wins']=[]; res=g['static_ok'](p,z); g['wins']=WINS
    if isinstance(res,str) and res!='param': return res
    return 'ok',new
WINS=g['wins']
random.seed(3)
exec(post.split('free=[z for z')[0].replace('ref=run(img)',''),g)
run=g['run']; ref=run(img)
free=[z for z in range(B.BASE,B.LAST+1) if zero(img[z]) and z not in prot]
pairs=[(p,z) for z in free for p in range(max(B.BASE,z-24),z) if not zero(img[p])]
st={}; okp={}
for p,z in pairs:
    r=slide2(p,z); k=r if isinstance(r,str) else 'ok'; st[k]=st.get(k,0)+1
    if k=='ok': okp.setdefault(p,[]).append((z,r[1]))
print(g['name'],'static',st,'insertion points',len(okp))
for k in ks: print('  site %x: points in k+2..k+40:'%k,' '.join('%x(%d)'%(p,len(v)) for p,v in sorted(okp.items()) if k+2<=p<=k+40))
items=[(p,z,new) for p,v in okp.items() for z,new in v]; random.shuffle(items); bad=0
for p,z,new in items[:NT]:
    if run(new)!=ref: bad+=1; print('  differs', hex(p), hex(z))
print('  sim check', min(NT,len(items)), 'accepted slides, differing:', bad)
