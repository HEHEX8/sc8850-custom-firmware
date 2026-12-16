import sys, os
import numpy as np
sys.argv, args = sys.argv[:1], sys.argv[1:]
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'emucmp.py')).read().split('for seed in range(4):')[0].replace("ra, rb, typ, cells = sys.argv[1], sys.argv[2], int(sys.argv[3],16), sys.argv[4]", ""))
typ, cells = int(args[0], 16), args[1]
st = render(args[2], typ, 0, {'XPTRACE_LSP_FIXCELLS': cells})
st0 = render(args[2], typ, 0, {})
for r in args[3:]:
    a = render(r, typ, 0, {})
    n = min(len(a), len(st)); d = a[:n] - st[:n]; d0 = a[:n] - st0[:n]
    sig = np.sqrt((st[int(1.9*E.SR):int(3.5*E.SR)] ** 2).mean())
    print('%04x %-12s vs stock+ideal: max |d| %.0f rms %.2f | vs stock: max %.0f rms %.2f | signal rms %.0f' % (typ, os.path.basename(r), abs(d).max(), np.sqrt((d**2).mean()), abs(d0).max(), np.sqrt((d0**2).mean()), sig))
