"""ERAM experiments on the module (round 88): the firmware loads the stock Stereo Delay (0x0150, ERAM on, its program
running), and words of the running program are rewritten through LSPWRITE (30 0D, Build 0041+); results are read with
the LSPDUMP sweep (30 0C). Helpers for interactive use:
    load_stereo_delay(); write(slots(slot, words)); common(sweep())
The stock reads at 0x02d / 0x057 (R[7a]) can serve as a known-good sensor; writes and reads added to the free tail
(0x075-0x16f) work too (keep them below the framework at 0x170)."""
import os,sys,time
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_lspprobe as P, sc8850_usbflash_send as H, sc8850_lspdump as D
from collections import Counter
def write(items):
    H.talk([H.dt1(P.LSPWRITE, b''.join(H.sept(a,2)+H.sept(w,4) for a,w in items[i:i+12])) for i in range(0,len(items),12)], listen=0.5)
def sweep():
    H.talk([H.dt1(D.LSPDUMP, bytes([1]))], listen=0.5); vals=[]
    for i in range(0,512,64): vals += D.P.peek_values(H.talk(D.peeks(512)[i//4:(i+64)//4], listen=0.5)) or []
    return [P.sx(x) for x in vals]
def load_stereo_delay():
    H.talk([P.gs_reset(), P.efx_type(0x0150)], listen=1.0)
def slots(start, words): return [(0x80+start+k, w) for k,w in enumerate(words)]
def common(v, n=4): return Counter(v).most_common(n)
