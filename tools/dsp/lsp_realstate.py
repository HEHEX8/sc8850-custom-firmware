"""Run an EFX program in the LSP model from the state the emulator really has after loading it (xptrace
dumplsp / lspring) with the emulator's own LSP input (XPTRACE_LSPIO): catches what a model run from a zero
state misses."""
import sys,os,subprocess,tempfile,numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X, lsp_blockfix as B
from sc8850_efx_tables import gs
from lsp_sim import Lsp
from lspfast import Fast
def capture(t, roms='local/builds/archive/work/roms_junction', tail=3.0):
    d=tempfile.mkdtemp()
    def script(full):
        s=X.Script(); s.wait(0.3); s.reset(); s.program(0,0,0,0)
        s.lines+=[gs(0x400300,[t>>8,t&0xff]),'wait 12800',gs(0x404122,[1]),'wait 3200',f'dumplsp {d}/live',f'lspring {d}/ring0']
        if full:
            for cc in (91,93,94): s.midi(bytes([0xB0,cc,0]))
            for k in (48,60,64,67): s.midi(bytes([0x90,k,110])); s.wait(0.3)
            s.wait(0.7); s.midi(bytes([0xB0,123,0])); s.wait(tail)
        return s.lines
    for full,name in ((False,'pre'),(True,'io')):
        env=dict(os.environ,XPTRACE_LSPIO=d+'/'+name)
        subprocess.run([X.DRIVER,os.path.abspath(roms),X.WAVE,d+'/t'],input='\n'.join(script(full))+'\n',text=True,capture_output=True,env=env)
    n0=len(np.fromfile(d+'/pre',np.int32))//4
    io=np.fromfile(d+'/io',np.int32).reshape(-1,4)[n0:]
    live=Lsp.read_dumplsp(d+'/live'); ring,accs=Lsp.read_lspring(d+'/ring0')
    return live,ring,accs,io
def run(live,ring,accs,io,w,prog,both=False):
    fwh,fwt=live[:10],live[0x170:]
    p=list(prog)
    for i in range(len(w)):
        if live[10+i]!=w[i] and i<len(p) and p[i]==w[i]: p[i]=live[10+i]
    img=list(fwh)+p+[0]*(0x170-10-len(p))+list(fwt); img+= [0]*(384-len(img))
    f=Fast(img); f.load_ring(ring,accs); o,oR=f.run(len(io),io[:,0],io[:,1])
    if both:
        return np.concatenate([o,oR])   # min / max over both channels
    return o
