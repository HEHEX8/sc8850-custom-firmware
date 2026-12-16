# 実機の quick と同じ SMF (hw_b92 のもの) をエミュで描画し、同じ採点で予想値を出す。使い方: emu_predict.py 版...
import os,subprocess,sys,concurrent.futures as CF
os.chdir(os.path.abspath(__file__).split('/local/')[0]); sys.path.insert(0,'tools'); import toolpath, xp_probe as X
V='local/analysis/latency_tuning/hw_verify'; H='local/analysis/latency_tuning/hw_b92'; PY='local/venv/bin/python'
CASES={'chord_8':29,'chord_32':29,'steal_32':18,'free_32':18}
def one(a):
    n,c=a; img=f'local/builds/build{n}/R01678145_custom_b{n:04d}.bin'; out=f'{V}/emu/b{n:04d}_{c}.npy'
    if not os.path.exists(out):
        subprocess.run([PY,f'{V}/emu_render.py',X.DRIVER,img,f'{H}/{c}.mid',str(CASES[c]),out],env=dict(os.environ,USB='1'),capture_output=True)
    r=subprocess.run([PY,'tools/hwtest/sc8850_hwburst.py','score',out,f'{H}/{c}.mid.json'],capture_output=True,text=True)
    return n,c,(r.stdout+r.stderr).strip().splitlines()[-1]
jobs=[(int(n),c) for n in sys.argv[1:] for c in CASES]
with CF.ThreadPoolExecutor(9) as ex:
    res=list(ex.map(one,jobs))
with open(f'{V}/emu/results.txt','a') as f:
    for n,c,l in res: print(f'b{n:04d} {c} {l}'); f.write(f'b{n:04d} {c} {l}\n')
