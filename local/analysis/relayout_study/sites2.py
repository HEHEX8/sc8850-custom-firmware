import sys,os
n=sys.argv[1]; ks=[int(x,16) for x in sys.argv[2:]]
sys.argv=['x',n,'0']
src=open(os.path.join(os.path.dirname(__file__),'slide.py')).read().split('random.seed(2)')[0]
g={'__name__':'m'}; exec(src.replace("import os; IGNP=os.environ.get('IGNP')",""),g)
for ign in ('','1'):
    g['IGNP']=ign
    img,prot,zero,B=g['img'],g['prot'],g['zero'],g['B']
    free=[z for z in range(B.BASE,B.LAST+1) if zero(img[z]) and z not in prot]
    for k in ks:
        ok={}
        for z in free:
            for p in range(max(B.BASE,z-24),z):
                if zero(img[p]) or not (k+2<=p<=k+40): continue
                if not isinstance(g['static_ok'](p,z),str): ok.setdefault(p,[]).append(z)
        print(g['name'],'パラメーターは動かせる' if ign else 'パラメーターは固定','場所 k=%x'%k,'k+2..k+40 で 1 回ずらして差し込める所:',' '.join('%x(%d)'%(p,len(v)) for p,v in sorted(ok.items())))
    print('  近くのパラメーターの枠:', ' '.join('%x'%p for p in sorted(prot) if any(k<=p<=k+40 for k in ks)))
