#!/usr/bin/env python3
"""計測用の SC-8850 エミュ (手元の xptrace) のパネルと液晶の補助。ボタンを押し、
エンコーダーを回し、液晶を PBM/PNG に撮る。

    from xp_ui import B, run, pbm, png
    imgs = run([('snap',), ('btn', 'Instrument'), ('snap',)], 'out.png')

B はボタンの名前を基板の Sc8850Button の番号 (ファームのキーコードでもある) へ引く。
xptrace の環境変数 (local/xptrace/xptrace.cpp を見る): XPTRACE_BOOTBUTTONS=<hex> を
XPTRACE_BOOTALL=1、XPTRACE_BOOTSCAN=1 と合わせると、電源投入の間キーを押したままにする (ブート ROM のキーの表 0x11a4:
F2+EDIT+EXIT+MUTE はプログラムのアップデーター、F3+EDIT+EXIT+MUTE はパラメーターのアップデーター、F3+PART<+DEC は版、
F3+PART<+INC は試験モード、XPTRACE_DIN=1 と合わせる)。
"""
import sys, os, subprocess, tempfile, zlib, struct
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import numpy as np, xp_probe as X
B={n:i for i,n in enumerate('Edit PartLeft PartRight Drum Variation Instrument Effects Exit Enter Shift Solo Mute Dec Inc F1 F2 F3 F4 InstMap ValuePush PreviewPush'.split())}
def pbm(path):
    t=open(path).read().split('\n'); w,h=map(int,t[1].split()); return np.array([[c=='1' for c in r] for r in t[2:2+h]])
def png(imgs, path, scale=3):
    a=np.concatenate([np.pad(i,((2,2),(2,2)),constant_values=False) for i in imgs],0)
    a=np.kron(a,np.ones((scale,scale),bool)); h,w=a.shape
    raw=b''.join(b'\0'+bytes((~a[y]).astype(np.uint8)*255) for y in range(h))
    def ch(t,d): return struct.pack('>I',len(d))+t+d+struct.pack('>I',zlib.crc32(t+d))
    open(path,'wb').write(b'\x89PNG\r\n\x1a\n'+ch(b'IHDR',struct.pack('>IIBBBBB',w,h,8,0,0,0,0))+ch(b'IDAT',zlib.compress(raw))+ch(b'IEND',b''))
def run(steps, out, env=None, trace=None):
    """steps: ('btn',name) | ('enc',d) | ('wait',s) | ('snap',) | ('midi',bytes) | 生の文字列 の並び"""
    tmp=tempfile.mkdtemp(); lines=['writes 0']; shots=[]
    for st in steps:
        if isinstance(st,str): lines.append(st)
        elif st[0]=='btn': lines+=[f'button {B[st[1]]} 1','wait 3200',f'button {B[st[1]]} 0','wait 9600']
        elif st[0]=='hold': lines+=[f'button {B[st[1]]} 1',f'wait {int(st[2]*32000)}',f'button {B[st[1]]} 0','wait 6400']
        elif st[0]=='enc': lines+=[f'encoder {st[1]}','wait 6400']
        elif st[0]=='wait': lines.append(f'wait {int(st[1]*32000)}')
        elif st[0]=='midi': lines.append('midi '+' '.join(f'{b:02x}' for b in st[1]))
        elif st[0]=='snap': p=os.path.join(tmp,f'{len(shots)}.pbm'); shots.append(p); lines.append('lcd '+p)
    e=dict(os.environ); e.update(env or {})
    subprocess.run([X.DRIVER,X.ROMS,X.WAVE,trace or os.path.join(tmp,'t')],input='\n'.join(lines)+'\n',text=True,check=True,capture_output=True,env=e)
    imgs=[pbm(p) for p in shots]
    if out: png(imgs,out)
    return imgs
