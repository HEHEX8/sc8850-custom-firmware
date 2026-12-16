# 再起動のあと 1 秒ごとに画面を取り出す。使い方: bootlcd.py IMAGE OUTPREFIX 秒
import sys,os,subprocess
sys.path.insert(0,'tools'); import toolpath
import sc8850_bench as B, xp_probe as X
img,out,sec=sys.argv[1],sys.argv[2],int(sys.argv[3])
lines=['writes 0','wait 3200','reboot']
for k in range(sec): lines+=['wait 32000',f'lcd {out}_{k+1:02d}.pbm']
subprocess.run([X.DRIVER,B.emu_roms(img),X.WAVE,'/dev/null'],input='\n'.join(lines)+'\n',text=True,capture_output=True)
