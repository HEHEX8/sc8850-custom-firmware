# A02 のノートごとに、基音 (と 2 倍音) の帯域の強さを測る。引数: 録音 (.npy, int 24 bit か float) と時刻のずれ (秒)
import sys,numpy as np
SR=32000
def notes(lo,hi):
    out={};res=[]
    for l in open(sys.argv[1]):
        p=l.split()
        if len(p)<6 or p[3]!='91': continue
        t=float(p[0]);k=int(p[4],16);v=int(p[5],16)
        if v: out[k]=t
        elif k in out:
            if lo<=out[k]<=hi: res.append((out[k],t,k))
            del out[k]
    return res
def band(x,t0,t1,f):
    s=x[int(t0*SR):int(t1*SR)].mean(axis=1)
    if len(s)<512: return -200
    s=s*np.hanning(len(s)); F=np.fft.rfft(s); fr=np.fft.rfftfreq(len(s),1/SR)
    m=(abs(fr-f)<f*0.03)|(abs(fr-2*f)<f*0.06)
    return 10*np.log10((abs(F[m])**2).sum()/len(s)+1e-30)
files=sys.argv[2:]
xs=[]
for f in files:
    name,off=f.split('@'); x=np.load(name).astype(float)
    if x.max()>4: x=x/2**23
    xs.append((name.split('/')[-1],x,float(off)))
for lo,hi in [(104,110),(188,194)]:
    print(f'--- {lo}〜{hi} 秒')
    for (t0,t1,k) in notes(lo,hi):
        f=440*2**((k-69)/12)
        print(f'{t0:8.3f} 鍵 {k:3d} {f:6.0f} Hz '+'  '.join(f'{n[:14]:>14} {band(x,t0+off+0.03,t1+off,f):6.1f}' for n,x,off in xs))
