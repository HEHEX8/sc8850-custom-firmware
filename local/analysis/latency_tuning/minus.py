# 改造を 1 つずつ外した像を作る (build_custom と同じ手順のうち SH の改造だけ。LSP・起動画面・版の刻印は 0083 の像から取る)
import sys,os
sys.path.insert(0,'tools'); sys.path.insert(0,'tools/custom'); import toolpath
import sc8850_mods as M
out=sys.argv[1]
stock=open('local/rom/stock/sc8850_program.bin','rb').read()
mods={k:getattr(M,k) for k in ['SU','SR','XK','MD','DF','DR','RF','SP','MF','BF','XB','XE','AM','HS','PM','PF','BX','UM','UF','NF','B2','PQ','UFL','RS','SL','ES','UO','MO']}
def build(skip):
    saved={}
    for k in skip:
        m=mods[k]
        for fn in ('image_patches','patches','build_patches','late_patches'):
            if hasattr(m,fn):
                saved[(k,fn)]=getattr(m,fn); setattr(m,fn,lambda *a,**kw: [])
    try:
        img=M.apply(stock)
    finally:
        for (k,fn),f in saved.items(): setattr(mods[k],fn,f)
    return img
open(os.path.join(out,'all.bin'),'wb').write(build([]))
for k in mods:
    try:
        open(os.path.join(out,f'minus_{k}.bin'),'wb').write(build([k])); print(k,'ok')
    except Exception as e:
        print(k,'作れない',type(e).__name__,str(e)[:60])
