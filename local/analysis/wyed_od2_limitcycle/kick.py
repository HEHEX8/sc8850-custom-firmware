# OD1 / OD2 を曲と同じ設定にし、キックの値ごとに LSP のリングを全部その値にして、出力の残りを録る
# 使い方: kick.py 名前 値[,値...]
import sys,os,subprocess,time
import numpy as np
sys.path.insert(0,'tools'); import toolpath
import sc8850_lsptrack as T
H=T.H
SP=os.path.dirname(os.path.abspath(__file__))
name,vals=sys.argv[1],[int(v) for v in sys.argv[2].split(',')]
setup=['f0 41 10 42 12 40 00 7f 00 41 f7','wait:1000']+[l.split(None,3)[3] for l in open(os.path.join(SP,'all.txt'))
      if ' f0 41 10 42 12 40 0' in l and float(l.split()[0])<0.4 and ' 40 00 7f ' not in l]
setup+=['f0 41 10 42 12 40 03 15 50 58 f7','f0 41 10 42 12 40 03 04 30 09 f7','wait:2000']
subprocess.run([H.SYSEXIO,H.PORT,'wait:800']+setup+['listen:0.2'],capture_output=True)
def rec(path,sec):
    return subprocess.Popen(['ffmpeg','-hide_banner','-loglevel','error','-f','avfoundation','-i',':SC-8850 Capture','-t',str(sec),'-ar','32000','-ac','2','-c:a','pcm_s24le','-y',path])
def load(path):
    d=open(path,'rb').read(); p=d.find(b'data'); b=d[p+8:]; b=b[:len(b)//6*6]
    v=np.frombuffer(b,np.uint8).reshape(-1,3).astype(np.int32); x=(v[:,0]|(v[:,1]<<8)|(v[:,2]<<16))
    return np.where(x>=1<<23,x-(1<<24),x).reshape(-1,2).astype(np.int64)
for v in vals:
    path=os.path.join(SP,f'kick_{name}_{v}.wav'); ff=rec(path,8); time.sleep(0.5)
    msgs=[m.hex(' ') for m in T.kick_msgs(v)]
    subprocess.run([H.SYSEXIO,H.PORT,'wait:800']+msgs+['listen:0.1'],capture_output=True)
    ff.wait(); x=load(path); s=x[-4*32000:]
    r=s[16:]==s[:-16]
    print(f'{name} キック {v:7d}: 後半 4 s 非0 {np.count_nonzero(s):6d} 最大 {np.abs(s).max():6d} rms L {np.sqrt((s[:,0]**2).mean()):6.1f} R {np.sqrt((s[:,1]**2).mean()):6.1f}  周期 16 の一致 {r.mean():.2f}'); sys.stdout.flush()
