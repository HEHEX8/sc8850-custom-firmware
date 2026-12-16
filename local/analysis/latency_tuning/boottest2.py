# 電源の入れ直し (reboot) のあと、何秒で RQ1 に答えるか。使い方: boottest.py IMAGE
import sys,os,subprocess,tempfile
sys.path.insert(0,'tools'); import toolpath
import sc8850_bench as B, xp_probe as X
img=sys.argv[1]; d=tempfile.mkdtemp(); tr=os.path.join(d,'t')
lines=['writes 0','wait 3200','reboot']
for k in range(60):
    lines+=['wait 8000','midip 0 f0 41 10 42 11 40 00 04 00 00 01 3b f7','midi f0 41 10 42 11 40 00 04 00 00 01 3b f7','midiout']
subprocess.run([X.DRIVER,B.emu_roms(img),X.WAVE,tr],input='\n'.join(lines)+'\n',text=True,capture_output=True)
rep=[int(l.split()[1]) for l in open(tr) if l.startswith('MU') and '40 00 04' in l]
repd=[int(l.split()[1]) for l in open(tr) if l.startswith('MO') and '40 00 04' in l]
exc=[l for l in open(tr) if 'exc' in l.lower()][:2]
print(os.path.basename(img),'DIN の最初の返事',round((repd[0]-323200)/32000,2) if repd else None,'USB の最初の返事',round((rep[0]-320000-3200)/32000,2) if rep else None,'s 後 (再起動から)', '返事の数',len(rep), exc)
