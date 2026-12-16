# 1 台と K 台の描画を比べる: 曲全体の音量、50 ms ごとの音量の差、オクターブごとの長時間スペクトルの差、奪い取りで鳴りかけの音を消した数 (影の本数)
import glob, re, sys, numpy as np
from scipy.io import wavfile
import os
D = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'work')   # run.sh の出力
def load(f):
    _, x = wavfile.read(f); return x.astype(np.float64) / 32768
def ghosts(tag):
    n = 0
    for f in glob.glob(f'{D}/{tag}.dbg*'):
        for l in open(f):
            m = re.match(r'ghostdamp XP\d: 影 (\d+) 本', l)
            if m: n += int(m.group(1))
    return n
def db(v): return 20 * np.log10(max(v, 1e-12))
for s in sys.argv[1:]:
    units = sorted(int(f.split('_u')[1].split('.')[0]) for f in glob.glob(f'{D}/{s}_u[0-9].wav'))
    a = load(f'{D}/{s}_u1.wav')
    print(f'== {s}  影 (奪い取りで鳴りかけの音を消した数): ' + ', '.join(f'{u} 台 {ghosts(f"{s}_u{u}")}' for u in units))
    for u in units[1:]:
        b = load(f'{D}/{s}_u{u}.wav'); n = min(len(a), len(b)); x, y = a[:n], b[:n]
        w = 1600; m = n // w
        rx = np.sqrt((x[:m*w].reshape(m, w, 2) ** 2).mean(axis=(1, 2))); ry = np.sqrt((y[:m*w].reshape(m, w, 2) ** 2).mean(axis=(1, 2)))
        ok = rx > max(10 ** (-50 / 20), rx.max() * 1e-3)
        if not ok.any(): ok = rx > 0
        d = 20 * np.log10(ry[ok] / rx[ok])
        print(f'  {u} 台: 全体の RMS {db(np.sqrt((x**2).mean())):.2f} → {db(np.sqrt((y**2).mean())):.2f} dBFS、ピーク {db(np.abs(x).max()):.1f} → {db(np.abs(y).max()):.1f}')
        print(f'        50 ms ごとの差 (dB): 中央値 {np.median(d):+.2f}、|差| の 90 % {np.percentile(np.abs(d), 90):.2f}、99 % {np.percentile(np.abs(d), 99):.2f}、最大 {np.abs(d).max():.2f} ({ok.sum()} 区間)')
        # 1 台より大きくなった区間 (奪われずに残った音の分) と小さくなった区間
        print(f'        +1 dB より大きい区間 {np.mean(d > 1) * 100:.1f} %、-1 dB より小さい区間 {np.mean(d < -1) * 100:.1f} %')
        X = np.abs(np.fft.rfft(x.mean(1))) ** 2; Y = np.abs(np.fft.rfft(y.mean(1))) ** 2; f = np.fft.rfftfreq(n, 1 / 32000)
        bands = [(lo, lo * 2) for lo in (31.25, 62.5, 125, 250, 500, 1000, 2000, 4000, 8000)]
        print('        オクターブごとの差 (dB): ' + ' '.join(f'{int(lo)}:{10*np.log10(Y[(f>=lo)&(f<hi)].sum()/X[(f>=lo)&(f<hi)].sum()):+.2f}' for lo, hi in bands))
