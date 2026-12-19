# PNG の連番 → pack 済みのコマ (npz)。<PIL のある python> prep.py DIR OUT.npz [先頭 末尾]
import sys, os, glob
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../tools/custom'))
import sc8850_bitmapfx as FX
fs = sorted(glob.glob(os.path.join(sys.argv[1], '*.png')))
if len(sys.argv) > 4:
    fs = fs[int(sys.argv[3]):int(sys.argv[4])]
bufs = np.array([np.frombuffer(FX.pack((~(np.asarray(Image.open(f).convert('L')) >= 128)).tolist()), np.uint8) for f in fs])
np.savez_compressed(sys.argv[2], bufs=bufs); print(len(bufs))
