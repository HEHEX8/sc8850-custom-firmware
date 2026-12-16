# 使い方: cutsmf.py IN.mid OUT.mid STOP_SEC : STOP 秒までのチャンネル・SysEx・テンポのイベントだけの format 0
import sys,struct
sys.path.insert(0,'tools'); import toolpath
import smf_to_xptrace as S
evs,tempos,div=S.events(sys.argv[1]); stop=float(sys.argv[3])
def sec_of(t):
    sec,lt,tempo=0.0,0,tempos[0][1]
    for tt,tp in tempos:
        if tt>t: break
        sec+=(tt-lt)*tempo/div/1e6; lt,tempo=tt,tp
    return sec+(t-lt)*tempo/div/1e6
allev=[(t,0,('tempo',v)) for t,v in tempos]+[(t,1,('m',m)) for t,m,p in evs]
allev=[e for e in sorted(allev,key=lambda e:(e[0],e[1])) if sec_of(e[0])<=stop]
def vlq(n):
    b=[n&0x7f]; n>>=7
    while n: b.append(0x80|(n&0x7f)); n>>=7
    return bytes(reversed(b))
out=b'';last=0
for t,_,(k,v) in allev:
    out+=vlq(t-last); last=t
    if k=='tempo': out+=b'\xff\x51\x03'+v.to_bytes(3,'big')
    elif v[0]==0xf0: out+=b'\xf0'+vlq(len(v)-1)+v[1:]
    else: out+=v
# 切った時刻にアプリの一時停止と同じ CC120 / CC123 を全チャンネルに
tick=max(e[0] for e in allev)
for c in range(16): out+=vlq(0)+bytes([0xb0|c,120,0])+vlq(0)+bytes([0xb0|c,123,0])
out+=b'\x00\xff\x2f\x00'
open(sys.argv[2],'wb').write(b'MThd'+struct.pack('>IHHH',6,0,1,div)+b'MTrk'+struct.pack('>I',len(out))+out)
print(len(allev),'イベント、最後',round(sec_of(allev[-1][0]),3),'s')
