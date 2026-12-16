"""録音の 0.5 秒ごとの音量 (dBFS) を並べる"""
import sys
import numpy as np
from scipy.io import wavfile
sr, a = wavfile.read(sys.argv[1])
a = a.astype(float) / (2**31 if a.dtype == np.int32 else 2**15 if a.dtype == np.int16 else 1)
m = a.mean(1) if a.ndim > 1 else a
h = sr // 2
print(' '.join(f'{20*np.log10(np.sqrt(np.mean(m[i:i+h]**2))+1e-9):.0f}' for i in range(0, len(m) - h, h)))
