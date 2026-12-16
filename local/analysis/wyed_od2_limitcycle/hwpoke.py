# 実機の LSP のプログラムに語を書く。使い方: hwpoke.py SLOT=WORD[,SLOT=WORD...] (16 進、SLOT はプログラムの位置)
import sys
sys.path.insert(0,'tools'); import toolpath
import sc8850_lsptrack as T
H,P=T.H,T.P
items=[(0x80+int(a,16),int(b,16)) for a,b in (x.split('=') for x in sys.argv[1].split(','))]
H.talk([H.dt1(P.LSPWRITE,b''.join(H.sept(x,2)+H.sept(w,4) for x,w in items))],listen=0.3)
print('書いた',[(hex(x-0x80),hex(w)) for x,w in items])
