# 奪い取りを起こす試験の SMF を作る (第 117 回): 128 音 (ch1 と ch3 に 64 音ずつ) を押さえ、その上から ch2 に新しい音を 0.2 秒ごとに 16 回足す
# 引数: 出力.mid 音色 (PC-1、既定 16 = オルガン) [CC0 (既定 0、80 と 8 で Sine Wave)]
import struct, sys
def vlq(v):
    b=[v&0x7f]; v>>=7
    while v: b.insert(0,(v&0x7f)|0x80); v>>=7
    return bytes(b)
prog=int(sys.argv[2]) if len(sys.argv)>2 else 16
ev=[]  # (tick, bytes)  480 tick = 0.5 秒 (120 BPM)
bank=int(sys.argv[3]) if len(sys.argv)>3 else 0
for c in range(3): ev.append((0,bytes([0xB0|c,0,bank])))
ev.append((0,bytes([0xC0,prog]))); ev.append((0,bytes([0xC1,prog]))); ev.append((0,bytes([0xC2,prog])))
for i,n in enumerate(range(36,100)): ev.append((10+i,bytes([0x90,n,70]))); ev.append((80+i,bytes([0x92,n,70])))
for k in range(16):
    t=1920+k*192; n=60+(k*7)%24
    ev.append((t,bytes([0x91,n,100]))); ev.append((t+150,bytes([0x81,n,0])))
for n in range(36,100): ev.append((6000,bytes([0x80,n,0]))); ev.append((6000,bytes([0x82,n,0])))
ev.sort(key=lambda e:e[0])
trk=b''; last=0
for t,b in ev: trk+=vlq(t-last)+b; last=t
trk+=b'\x00\xff\x2f\x00'
open(sys.argv[1],'wb').write(b'MThd'+struct.pack('>IHHH',6,0,1,480)+b'MTrk'+struct.pack('>I',len(trk))+trk)
