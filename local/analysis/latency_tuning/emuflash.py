# エミュで USB の書き換え (OLD → NEW) を実機と同じ命令で流し、再起動のあと答えるか・フラッシュが NEW になったかを見る
import sys,os,subprocess,tempfile
sys.path.insert(0,'tools'); import toolpath
import sc8850_usbflash_send as H, sc8850_bench as B, xp_probe as X
old,new=open(sys.argv[1],'rb').read(),open(sys.argv[2],'rb').read()
diff=[p for p in range(H.PAGES) if H.page_hash(old,p)!=H.page_hash(new,p)]
recs=H.records(new,diff,old); msgs,count,total=H.stage_messages(recs)
msgs=msgs+[H.dt1(H.COMMIT, H.sept(count,3)+H.sept(total,5))]
lines=['writes 0','wait 32000']
for m in msgs: lines+=[f'midip 0 {m.hex(" ")}','wait 1600']
lines+=['midiout','wait 320000']
for k in range(30): lines+=['midip 0 f0 41 10 42 11 40 00 04 00 00 01 3b f7','wait 8000']
d=tempfile.mkdtemp(); tr=os.path.join(d,'t'); lines+=['midiout',f'dumpflash prog {d}/prog.bin']
p=subprocess.run([X.DRIVER,B.emu_roms(sys.argv[1]),X.WAVE,tr],input='\n'.join(lines)+'\n',text=True,capture_output=True)
rep=[l for l in open(tr) if l.startswith(('MU','MO'))]
st=[l for l in rep if ' 30 7f' in l.lower()][:3]
rq=[int(l.split()[1]) for l in rep if '40 00 04' in l]
fl=open(f'{d}/prog.bin','rb').read() if os.path.exists(f'{d}/prog.bin') else b''
print('記録',count,'返事 (STATUS など)',[l.strip()[:60] for l in st])
print('書き換え後のフラッシュが NEW と同じ:', fl==new, ' 違うページ', [p for p in range(H.PAGES) if fl and H.page_hash(fl,p)!=H.page_hash(new,p)][:8])
print('RQ1 の返事', len(rq), '最初', round(rq[0]/32000,2) if rq else None)
