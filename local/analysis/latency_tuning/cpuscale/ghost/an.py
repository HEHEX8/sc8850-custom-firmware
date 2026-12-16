# 奪い取りの瞬間の前後で、高い帯域 (8 kHz より上) の山と、1 サンプルの段差の最大を比べる (第 117 回)
# work/p{音色}_g0.wav (影なし) と work/p{音色}_g1.wav (影あり) を比べる。run.sh が作る。引数: 音色の番号 (既定 16 80)
import os, sys, numpy as np
W=os.path.join(os.path.dirname(os.path.abspath(__file__)),'work')
from scipy.io import wavfile
from scipy.signal import butter, sosfilt
sos=butter(8,8000,'hp',fs=32000,output='sos')
def load(f):
    r,x=wavfile.read(f); x=x.astype(np.float64)/32768; return x
for p in [int(v) for v in sys.argv[1:]] or (16,80):
    a=load(f'{W}/p{p}_g0.wav'); b=load(f'{W}/p{p}_g1.wav')
    ha=sosfilt(sos,a,axis=0); hb=sosfilt(sos,b,axis=0)
    # 押さえた和音が鳴り揃った後の静かな区間 (1.2〜1.9 s) を基準の床にする
    fa=np.abs(ha[38400:60800]).max(); fb=np.abs(hb[38400:60800]).max()
    print(f'prog {p}: 基準の区間の高域の最大  影なし {20*np.log10(fa):6.1f} dBFS  影あり {20*np.log10(fb):6.1f} dBFS')
    ra=[];rb=[]
    for k in range(16):
        t0=int((2.0+k*0.2)*32000); s=slice(t0-320,t0+3200)
        ra.append(np.abs(ha[s]).max()); rb.append(np.abs(hb[s]).max())
    ra=20*np.log10(np.array(ra)); rb=20*np.log10(np.array(rb))
    print('  奪い取りの前後 100 ms の高域の最大 (dBFS) 影なし:', ' '.join(f'{v:5.1f}' for v in ra))
    print('                                          影あり:', ' '.join(f'{v:5.1f}' for v in rb))
    da=np.abs(np.diff(a,axis=0))[64000:166400].max(); db=np.abs(np.diff(b,axis=0))[64000:166400].max()
    print(f'  2〜5.2 s の隣り合う標本の段差の最大  影なし {da:.4f}  影あり {db:.4f}')
    # 全体の差: 影ありは新しい音が早く出るので、ずらして合わせたときの残り
    d=b-a; print(f'  そのままの差の最大 {20*np.log10(np.abs(d).max()+1e-12):.1f} dBFS / 全体の最大 {20*np.log10(np.abs(a).max()):.1f} dBFS')
