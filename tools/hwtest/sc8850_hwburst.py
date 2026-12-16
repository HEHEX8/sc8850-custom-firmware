#!/usr/bin/env python3
"""実機でノート・オンの塊の遅れを音で測る (2026-10-21、発音の遅れのチューンナップ)。

塊のパート (60 パート、Strings) は音量 0 (ボイスは割り当てられる)、塊の 0.3 s 前に D14 の目印 (Piano 1 の鍵 108) を基準に鳴らし、
塊の直後の D16 の目印の立ち上がりまでの時間 − 0.3 s を遅れとする。steal: 60 パートで 2 音ずつ伸ばしてボイスを埋める。+off: 前の回のノート・オフを塊と同時に。

    local/venv/bin/python tools/hwtest/sc8850_hwburst.py make OUT.mid N REPS steal|free[+off] [PROG] [GAP]   (既定 48 = Strings、1.0 s。ふつうの和音は 0 2)
    local/bin/smfplay "SC-8850 Part" OUT.mid を流しながら録音 (ffmpeg -f avfoundation -i ":SC-8850 Capture" ...)
    local/venv/bin/python tools/hwtest/sc8850_hwburst.py score 録音.wav|描画.npy OUT.mid.json
エミュの描画 (.npy) も同じ score で測れる (エミュの XP の書き込みで測る tools/firmware/sc8850_burstbench.py とよく合う)。
"""
# 実機で塊の遅れを音で測る。make: SMF を作る / score: 録音から遅れを出す
#   hwburst.py make OUT.mid N REPS steal|free     hwburst.py score REC.wav OUT.mid.json
import sys,struct,json
import numpy as np
SR=32000
def make(out,n,reps,mode,prog=48,gap=1.0):
    import os; P=int(os.environ.get('HWB_PORTS','4')); Q=P-1   # HWB_PORTS=2: DIN の 2 本 (A / B) だけで (2026-10-21、純正は USB が使えないので)
    offs_together = mode.endswith('+off'); mode = mode.replace('+off','')
    ev=[]; at=lambda s,p,b: ev.append((s,p,bytes(b)))
    for p in range(P): at(0.1,p,bytes.fromhex('f04110421240007f0041f7'))
    ps=[(p,c) for p in range(P) for c in range(16) if (p,c) not in ((Q,15),(Q,13)) and c!=9]
    for i,(p,c) in enumerate(ps):
        at(0.6+0.002*i,p,[0xc0|c,prog]); at(0.6+0.002*i,p,[0xb0|c,7,0])
    for c in (13,15): at(0.8,Q,[0xc0|c,0]); at(0.8,Q,[0xb0|c,7,100])
    t=1.2
    if mode=='steal':
        for i,(p,c) in enumerate(ps):
            for k in range(2): at(t+0.003*i,p,[0x90|c,36+2*k+(i%12),80])
        t+=1.0
    table=[]
    for r in range(reps):
        at(t,Q,[0x9d,108,127]); at(t+0.1,Q,[0x8d,108,0])          # 基準 (D14)
        tb=t+0.3; key=60+r%12
        for p,c in ps[:n]: at(tb,p,[0x90|c,key,100])
        at(tb,Q,[0x9f,108,127]); at(tb+0.1,Q,[0x8f,108,0])        # 目印 (D16) は塊の直後
        if offs_together:            # 前の回のノート・オフを、この回の塊と同じ時刻に (塊の前に並べる)
            if r: [at(tb-1e-6,p,[0x80|c,60+(r-1)%12,0]) for p,c in ps[:n]]
        else:
            for p,c in ps[:n]: at(tb+0.25,p,[0x80|c,key,0])
        table.append(dict(ref=round(t,4),probe=round(tb,4)))
        t+=gap
    ev.sort(key=lambda e:e[0])
    div=480; tick=lambda s: int(round(s*div*2))   # テンポ 120 (0.5 s / 拍)
    def vlq(x):
        b=[x&0x7f]; x>>=7
        while x: b.append(0x80|(x&0x7f)); x>>=7
        return bytes(reversed(b))
    trks=[]
    for p in range(P):
        d=b'\x00\xff\x21\x01'+bytes([p]); lt=0
        for s,pp,m in ev:
            if pp!=p: continue
            tk=tick(s); d+=vlq(tk-lt); lt=tk
            d+=(b'\xf0'+vlq(len(m)-1)+m[1:]) if m[0]==0xf0 else m
        d+=b'\x00\xff\x2f\x00'; trks.append(d)
    hdr=b'MThd'+struct.pack('>IHHH',6,1,P,div)
    open(out,'wb').write(hdr+b''.join(b'MTrk'+struct.pack('>I',len(d))+d for d in trks))
    json.dump(table,open(out+'.json','w')); print(len(table),'回、全長',round(t,1),'s')
def load(path):
    d=open(path,'rb').read(); p=d.find(b'data'); b=d[p+8:]; b=b[:len(b)//6*6]
    v=np.frombuffer(b,np.uint8).reshape(-1,3).astype(np.int32); x=(v[:,0]|(v[:,1]<<8)|(v[:,2]<<16))
    return np.where(x>=1<<23,x-(1<<24),x).reshape(-1,2).astype(float)
def onsets(a,tab,off):
    """各回の基準と目印の立ち上がり: 予定の時刻 (+ off) から 0.25 s 以内で、その区間の最大の 3 割を初めて超えた所"""
    def first(t):
        w=a[int((t+off-0.02)*SR):int((t+off+0.25)*SR)]
        k=np.argmax(w>w.max()*0.3); return t+off-0.02+k/SR
    return [(first(r['ref']),first(r['probe'])) for r in tab]
def score_arr(a,tab):
    # 録音の頭のずれ: 最初の基準の音の前後 2 s を探す
    w=a[:int((tab[0]['ref']+3)*SR)]; k=np.argmax(w>w.max()*0.3); off=k/SR-tab[0]['ref']
    lat=np.array([(p-r-(t['probe']-t['ref']))*1000 for (r,p),t in zip(onsets(a,tab,off),tab)])
    return lat
def score(rec,tabf):
    x=load(rec) if rec.endswith('.wav') else np.load(rec)
    lat=score_arr(np.abs(x).max(axis=1),json.load(open(tabf)))
    print(f'遅れ ms 中央値 {np.median(lat):.1f} 最大 {lat.max():.1f} 最小 {lat.min():.1f}  ({" ".join(f"{v:.1f}" for v in lat)})')
if sys.argv[1]=='make': make(sys.argv[2],int(sys.argv[3]),int(sys.argv[4]),sys.argv[5],*( [int(sys.argv[6])] if len(sys.argv)>6 else []),*( [float(sys.argv[7])] if len(sys.argv)>7 else []))
else: score(sys.argv[2],sys.argv[3])
