import numpy as np, glob, os, sys
S=sys.argv[1]
data=np.zeros(0x200000,bool); progR=np.zeros(0x100000,bool); progC=np.zeros(0x100000,bool); intR=np.zeros(0x10000,bool); intC=np.zeros(0x10000,bool); ramR=np.zeros(0x80000,bool)
jobs={}; jobsC={}
for f in sorted(glob.glob(S+'/cov/*.trace')):
    n=os.path.basename(f)[:-6]; dd=np.zeros(0x200000,bool); cc=np.zeros(0x110000,bool)
    with open(f) as fh:
        for line in fh:
            if line[0] not in 'RC' or line[1]!=' ': continue
            k,a,c=line.split(); a=int(a,16)
            if k=='R':
                if 0xd00000<=a<0xf00000: data[a-0xd00000]=dd[a-0xd00000]=True
                elif 0x200000<=a<0x300000: progR[a-0x200000]=True
                elif a<0x10000: intR[a]=True
                elif 0x1000000<=a<0x1080000: ramR[a-0x1000000]=True
            else:
                if 0x200000<=a<0x2fffff: progC[a-0x200000:a-0x200000+2]=True; cc[0x10000+a-0x200000]=True
                elif a<0x10000: intC[a:a+2]=True; cc[a]=True
    jobs[n]=dd; jobsC[n]=cc
np.savez_compressed(S+'/cov/cov.npz',data=data,progR=progR,progC=progC,intR=intR,intC=intC,ramR=ramR,**{'job_'+k:v for k,v in jobs.items()},**{'jobC_'+k:v for k,v in jobsC.items()})
print('data ROM read bytes', data.sum(), {k:int(v.sum()) for k,v in jobs.items()})
print('program ROM code', progC.sum(), 'data', progR.sum(), 'internal code', intC.sum(), 'data', intR.sum())
