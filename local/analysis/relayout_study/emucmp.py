"""raw emulator output: ROM A (relaid) vs ROM B (stock programs + XPTRACE_LSP_FIXCELLS), one EFX type, stimulus seeds"""
import sys, os, subprocess, tempfile
import numpy as np
sys.path.insert(0,'tools'); import toolpath
import xp_probe as X
import sc8850_efx_tables as T
sys.path.insert(0,'tools/bughunt'); import sc8850_efx_silence as E
ra, rb, typ, cells = sys.argv[1], sys.argv[2], int(sys.argv[3],16), sys.argv[4]
tail = 8
def render(roms, t, seed, env):
    keys, vel, hold = E.SEEDS[seed]
    lines = ['wait 32000', T.gs(0x40007f, [0]), 'wait 16000', T.gs(0x400300, [t >> 8, t & 0xff]), 'wait 3200',
             T.gs(0x404122, [1]), 'wait 6400', 'midi b0 5b 00', 'midi b0 5d 00', 'midi b0 07 7f', 'midi c0 00', 'wait 3200']
    lines += [f'midi 90 {n:02x} {vel:02x}' for n in keys] + [f'wait {hold}']
    lines += [f'midi 80 {n:02x} 00' for n in keys] + [f'wait {int(tail * E.SR)}']
    d = tempfile.mkdtemp(); raw = os.path.join(d, 'a.raw')
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(d, 't'), raw], input='\n'.join(lines) + '\n', text=True,
                   capture_output=True, env=dict(os.environ, **env))
    return np.round(np.fromfile(raw, np.float32).reshape(-1, 2).astype(np.float64) * 2 ** 23)
for seed in range(4):
    a = render(ra, typ, seed, {}); b = render(rb, typ, seed, {'XPTRACE_LSP_FIXCELLS': cells}); c = render(rb, typ, seed, {})
    n = min(len(a), len(b))
    dif = np.nonzero(np.any(a[:n] != b[:n], axis=1))[0]
    difc = np.nonzero(np.any(a[:n] != c[:n], axis=1))[0]
    print('%04x seed %d: %d samples, relaid vs stock+ideal: %d differ%s; relaid vs stock (no fix): %d differ; relaid tail rms %.2f' % (
        typ, seed, n, len(dif), (' (first %.3f s)' % (dif[0] / E.SR)) if len(dif) else '', len(difc),
        float(np.sqrt((a[-5 * E.SR:] ** 2).mean()))))
