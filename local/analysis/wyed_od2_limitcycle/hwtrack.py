# 今の状態のまま (設定・リセットなし) 実機の LSP のセルを 512 標本ずつ読む。使い方: hwtrack.py OUT.json SLOT CELL[,CELL...]
import sys,os,json,time
sys.path.insert(0,'tools'); import toolpath
import sc8850_lsptrack as T
H,D,P=T.H,T.D,T.P
out,slot,cells=sys.argv[1],int(sys.argv[2],16),[int(c,16) for c in sys.argv[3].split(',')]
res={}
for c in cells:
    words=T.probe(c,None,0x5b)
    items=[(0x80+slot+k,w) for k,w in enumerate(words)]
    H.talk([H.dt1(P.LSPWRITE,b''.join(H.sept(x,2)+H.sept(w,4) for x,w in items))],listen=0.3)
    time.sleep(0.3)
    H.talk([H.dt1(D.LSPDUMP,bytes([2])+H.sept(T.TAG,5))],listen=0.6)
    vals=[]; n=513
    for i in range(0,n,64):
        vals+=D.P.peek_values(H.talk(D.peeks(n)[i//4:(i+64)//4],listen=0.5)) or []
    v=[P.sx(x) for x in vals[:512]]; res[f'{c:02x}']=v
    print(f'{c:02x}', len(v), 'min',min(v),'max',max(v), v[:32]); sys.stdout.flush()
# 読み出しの 5 語を 0 に戻す
H.talk([H.dt1(P.LSPWRITE,b''.join(H.sept(0x80+slot+k,2)+H.sept(0,4) for k in range(5)))],listen=0.3)
json.dump(res,open(out,'w'))
