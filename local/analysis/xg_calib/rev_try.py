import sys, numpy as np
import dual as D, measure as M
ev = [(-0.5, bytes.fromhex('c0 7f')), (-0.5, bytes.fromhex('b0 5b 7f')), (-0.5, bytes.fromhex('b0 5d 00')), (-0.5, bytes.fromhex('b0 5e 00')),
      (-0.4, D.xg((2, 1, 0), 1, 0)),
      (0.0, bytes.fromhex('90 48 7f')), (0.05, bytes.fromhex('80 48 00'))]
r = D.run('try_hall1c', ev, 6)
for dev in ('mu', 'sc'):
    x = M.mono(r[dev])
    t = M.onset(x, 0.25)
    print(dev, '印からの音の立ち上がり', round(t, 3), 's、最大', round(20 * np.log10(np.abs(x).max()), 1), 'dBFS',
          'RT60', [round(v, 2) for v in M.rt60n(x, t, 6, tail_from=0.15)])
