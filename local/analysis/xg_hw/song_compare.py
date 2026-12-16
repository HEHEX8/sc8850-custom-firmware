#!/usr/bin/env python3
"""曲の録音を MU1000 と比べる (第 112 回、聞き比べ)。基準は song_dual.py の MU1000 の録音。

時刻を MU1000 にそろえ (包絡線の相互相関)、全体の大きさ (RMS) を MU1000 に合わせてから:
  帯域 (オクターブ 63 Hz〜16 kHz) ごとの MU1000 との差 (dB)、波高率 (100 ms ごとの RMS の 95 パーセンタイル / 中央値、dB = 強弱の幅)、
  左右の広がり (Side / Mid のエネルギー、dB)
聞く用: local/hwtest/xgdata/listen/<曲>_<版>.flac (同じ 40 秒、大きさ合わせ済み)、<曲>_ab.flac (MU1000 と 0119 を 5 秒ずつ交互、最初が MU1000)

    local/venv/bin/python local/analysis/xg_hw/song_compare.py 曲 開始秒|auto [版=ファイル名 ...]      (区間だけ流した録音は auto: 頭の無音を飛ばす)
"""
import os
import subprocess
import sys
import numpy as np

R = os.path.abspath(__file__).split('/local/')[0]
X = f'{R}/local/hwtest/xgdata'
OUT = f'{X}/listen'
SR = 32000
sys.path.insert(0, f'{R}/local/analysis/xg_calib')
import dual as D  # noqa: E402
import measure as M  # noqa: E402


def env(x, hop=320):
    m = x.mean(1)
    n = len(m) // hop
    return np.sqrt((m[:n * hop] ** 2).reshape(n, hop).mean(1))


def align(ref, x):
    """x を ref にそろえる (10 ms の包絡線の相互相関 → 標本の相互相関で細かく)"""
    a, b = env(ref[:SR * 90]), env(x[:SR * 90])
    n = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    c = np.fft.irfft(np.fft.rfft(a - a.mean(), n) * np.conj(np.fft.rfft(b - b.mean(), n)), n)
    lag = int(np.argmax(c))
    lag = lag - n if lag > n // 2 else lag
    lag *= 320
    x = np.concatenate([np.zeros((lag, 2)), x]) if lag > 0 else x[-lag:]
    return x


def bands(x):
    m = x.mean(1)
    seg = 8192
    k = (len(m) - seg) // (seg * 2)
    fr = np.lib.stride_tricks.sliding_window_view(m, seg)[::seg * 2][:k]
    P = (np.abs(np.fft.rfft(fr * np.hanning(seg), axis=1)) ** 2).sum(0)
    f = np.fft.rfftfreq(seg, 1 / SR)
    out = []
    for c in (63, 125, 250, 500, 1000, 2000, 4000, 8000, 16000):
        sel = (f >= c / np.sqrt(2)) & (f < min(c * np.sqrt(2), SR / 2))
        out.append(10 * np.log10(P[sel].sum() + 1e-30))
    return np.array(out)


def crest(x):
    e = 20 * np.log10(env(x, 3200) + 1e-9)
    e = e[e > e.max() - 50]
    return float(np.percentile(e, 95) - np.median(e))


def width(x):
    mid, side = (x[:, 0] + x[:, 1]) / 2, (x[:, 0] - x[:, 1]) / 2
    return float(10 * np.log10(np.mean(side ** 2) / np.mean(mid ** 2)))


def flac(x, path):
    x = np.clip(x, -1, 1).astype(np.float32)
    subprocess.run(['ffmpeg', '-loglevel', 'error', '-y', '-f', 'f32le', '-ar', str(SR), '-ac', '2', '-i', '-', '-c:a', 'flac', path], input=x.tobytes())


if __name__ == '__main__':
    song = sys.argv[1]
    vers = dict(a.split('=') for a in sys.argv[3:])
    os.makedirs(OUT, exist_ok=True)
    ref = D.load(f"{X}/{os.environ.get('REF', 'b0119')}_{song}_mu.wav")   # REF: MU1000 の録音の名前
    if sys.argv[2] == 'auto':     # 区間だけ流した録音は頭に設定を送る分の無音がある (2026-10-22、0 秒目から切って聞き比べが無音になった)
        e = np.convolve(np.sum(ref ** 2, 1), np.ones(320) / 320, 'same')
        t0 = max(0.0, int(np.argmax(e > 1e-5)) / SR - 0.2)
        print(f'鳴り始め {t0:.2f} 秒')
    else:
        t0 = float(sys.argv[2])
    ref_rms = np.sqrt(np.mean(ref ** 2))
    rows = {'MU1000': ref}
    for v, fn in vers.items():
        x = align(ref, D.load(f'{X}/{fn}'))
        n = min(len(ref), len(x))
        x = x[:n] * ref_rms / np.sqrt(np.mean(x[:n] ** 2))
        rows[v] = x
    n = min(len(r) for r in rows.values())
    bref = bands(rows['MU1000'][:n])
    print(f'{song}: 帯域ごとの MU1000 との差 dB (63 125 250 500 1k 2k 4k 8k 16k)、波高率 dB、左右の広がり dB')
    for v, x in rows.items():
        x = x[:n]
        bd = bands(x) - bref
        print(f'  {v:12s}', ' '.join(f'{d:+5.1f}' for d in bd), f'  波高率 {crest(x):4.1f}  広がり {width(x):+5.1f}')
        s, e = int(t0 * SR), int((t0 + 40) * SR)
        flac(x[s:e], f'{OUT}/{song}_{v}.flac')
    ab = os.environ.get('AB', '0119')
    if ab in rows:
        s = int(t0 * SR)
        parts = [rows['MU1000' if k % 2 == 0 else ab][s + k * 5 * SR:s + (k + 1) * 5 * SR] for k in range(8)]
        flac(np.concatenate(parts), f'{OUT}/{song}_ab.flac')
