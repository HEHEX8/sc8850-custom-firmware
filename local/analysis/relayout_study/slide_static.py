import sys,os,runpy
sys.argv=['x',sys.argv[1],'0']
src=open(os.path.join(os.path.dirname(__file__),'slide.py')).read().split('random.seed(2)')[0]
for ign in ('','1'):
    g={'__name__':'m'}; os.environ['IGNP']=ign
    exec(src.replace("import os; IGNP=os.environ.get('IGNP')",""),g); g['IGNP']=ign
    img,prot,zero=g['img'],g['prot'],g['zero']
    free=[z for z in range(g['B'].BASE,g['B'].LAST+1) if zero(img[z]) and z not in prot]
    pairs=[(p,z) for z in free for p in range(max(g['B'].BASE,z-24),z) if not zero(img[p])]
    st={}; okp=set()
    for p,z in pairs:
        r=g['static_ok'](p,z); k=r if isinstance(r,str) else 'ok'; st[k]=st.get(k,0)+1
        if k=='ok': okp.add(p)
    print(g['name'],'param-anchored' if not ign else 'params-relocatable', len(pairs), st, 'distinct insertion points', len(okp))
