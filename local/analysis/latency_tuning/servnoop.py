# SERV の処理 1 回ごとに、結果が前と変わったかを数える (2026-10-21、変化のない処理を飛ばす案の下調べ)。
#   ボイス: 0x21f118 が 248 B を作業場所 0x1004b78 へ写し入れ → 内蔵 ROM の計算 → 書き戻し (写すのは内蔵 ROM の 0x796.. の入口)
#   枠:     0x21f588 が 68 B を 0x1004c7a へ写し入れ → 0xc338 / 0xc8e6 → 書き戻し (写すのは内蔵 RAM の copy68)
# 書き戻しの値がその構造体の前の値と全部同じで、XP にもほかの RAM (一時置き場 0x1004c70-0x1004d00 を除く) にも書かなければ「変化なし」。
# 使い方: servnoop.py IMAGE SMF 秒 [始め秒]
import sys,os,subprocess,collections
sys.path.insert(0,'tools'); import toolpath
import smf_to_xptrace as S, sc8850_bench as B, xp_probe as X
img,smf,sec=sys.argv[1],sys.argv[2],float(sys.argv[3]); t0=float(sys.argv[4]) if len(sys.argv)>4 else 0
KINDS={'voice':(0x1004b78,248,lambda pc: 0x780<=pc<0x7e0),'slot':(0x1004c7a,68,lambda pc: 0xfffff374<=pc<0xfffff408)}
SCRATCH=(0x1004c70,0x1004d00)
s=S.script(smf,tail=0); lines,t=['writes 0'],0
for l in s.lines:
    if l.startswith('wait '):
        n=min(int(l.split()[1]),int(sec*32000)-t)
        if n<=0: break
        lines.append(f'wait {n}'); t+=n; continue
    lines.append(l)
env=dict(os.environ,XPTRACE_WRITEPC='a00000 1100000',XPTRACE_WRITESP='1')
p=subprocess.Popen([X.DRIVER,B.emu_roms(img),X.WAVE,'/dev/null'],stdin=subprocess.PIPE,stderr=subprocess.PIPE,stdout=subprocess.DEVNULL,text=True,env=env)
p.stdin.write('\n'.join(lines)+'\n'); p.stdin.close()
start=10*32000+int(t0*32000)
mem={}                                   # 構造体の番地 -> {オフセット(バイト): 値}
def bytes_of(a,w,v): return [(a+i,(v>>(8*(w-1-i)))&255) for i in range(w)]
calls=collections.defaultdict(list); cur=None
def close():
    global cur
    if cur is None: return
    k=cur['kind']; base=min(cur['out']) if cur['out'] else None
    changed=None
    if base is not None:
        m=mem.setdefault(base,{})
        changed=any(m.get(a-base)!=b for a,b in cur['out'].items())
        cur['chg']=[(a-base,m.get(a-base),b) for a,b in sorted(cur['out'].items()) if m.get(a-base)!=b]
        for a,b in cur['in'].items(): pass
        for a,b in cur['out'].items(): m[a-base]=b
    w0=KINDS[k][0]
    calls[k].append(dict(base=base,changed=changed,xp=cur['xp'],other=cur['other'],inb=bytes(cur['in'].get(w0+i,0) for i in range(KINDS[k][1])),chg=cur.get('chg'),oa=cur.get('oa'),scr=cur.get('scr')))
    cur=None
for l in p.stderr:
    if not l.startswith('W '): continue
    f=l.split()
    if len(f)<9: continue
    sm=int(f[1])
    if sm<start: continue
    a=int(f[2],16); w=int(f[3]); v=int(f[4],16); pc=int(f[5],16); sp=int(f[8],16)
    if not (0xfffffac4<sp<=0xfffffbf4): continue
    hit=None
    for k,(w0,n,isc) in KINDS.items():
        if isc(pc): hit=(k,w0,n)
    if hit:
        k,w0,n=hit
        if w0<=a<w0+n:                                   # 写し入れ
            if cur is None or cur['kind']!=k or cur['phase']=='out':
                close(); cur=dict(kind=k,phase='in',inn={},out={},xp=0,other=0,**{'in':{}})
            for x,b in bytes_of(a,w,v): cur['in'][x]=b
        else:                                            # 書き戻し
            if cur is not None and cur['kind']==k:
                cur['phase']='out'
                for x,b in bytes_of(a,w,v): cur['out'][x]=b
        continue
    if cur is None or cur['phase']=='out':
        continue
    if 0xa00000<=a<0xa90000: cur['xp']+=1
    elif KINDS[cur['kind']][0]<=a<KINDS[cur['kind']][0]+KINDS[cur['kind']][1]: pass
    elif SCRATCH[0]<=a<SCRATCH[1]: cur.setdefault('scr',[]).append((hex(a),w,hex(v),hex(pc)))
    else:
        cur['other']+=1; cur.setdefault('oa',[]).append((hex(a),w,hex(v),hex(pc)))
close()
import pickle
if os.environ.get('DUMP'): pickle.dump(dict(calls),open(os.environ['DUMP'],'wb'))
for k,cs in calls.items():
    n=len(cs); cs2=[c for c in cs if c['changed'] is not None]
    noop=[c for c in cs2 if not c['changed'] and not c['xp'] and not c['other']]
    print(f'{k}: {n} 回 (比べられた {len(cs2)}): 変化なし {len(noop)} ({100*len(noop)/max(len(cs2),1):.1f} %)、構造体が変わる {sum(1 for c in cs2 if c["changed"])}、'
          f'XP へ書く {sum(1 for c in cs2 if c["xp"])}、ほかの RAM へ書く {sum(1 for c in cs2 if c["other"])}')
