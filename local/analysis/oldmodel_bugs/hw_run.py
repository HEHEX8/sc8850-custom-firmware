#!/usr/bin/env python3
"""試験曲を実機 (既定は 03-SC-R5、取り込み基板の DIN Out 1) に流して録り、前後で RQ1 の返事が来るかを見る。

    local/venv/bin/python local/analysis/oldmodel_bugs/hw_run.py 曲.mid [--dev r5|pro]

出力: rec/曲名_機器.wav と、返事の有無。曲の後の確かめ: GS リセット → RQ1 (40 00 04) → 1 音 (鍵 60)。
"""
import argparse
import os
import subprocess
import time

R = os.path.abspath(__file__).split('/local/')[0]
HERE = os.path.dirname(os.path.abspath(__file__))
DEV = {'r5': ('03-SC-R5 Capture MIDI Out 1', '03-SC-R5 Capture MIDI In', '03-SC-R5 Capture'),
       'pro': ('SC-88Pro Capture MIDI Out 1', 'SC-88Pro Capture MIDI In', 'SC-88Pro Capture')}


def alive(out, inp):
    """GS リセットのあと RQ1 を 2 回送り、返事の数を返す"""
    p = subprocess.run([f'{R}/local/bin/sysexio', '--from', inp, out,
                        'dt1:40 00 7f:00', 'wait:300', 'rq1:40 00 04:1', 'wait:300', 'rq1:40 00 05:1',
                        'wait:200', '90 3c 64', 'wait:600', '80 3c 00', 'listen:1.5'],
                       capture_output=True, text=True, timeout=30)
    return sum(1 for x in p.stdout.splitlines() if ' IN ' in x and 'DT1' in x)


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('smf')
    ap.add_argument('--dev', default='r5')
    ap.add_argument('--secs', type=float, default=20)
    a = ap.parse_args()
    out, inp, rec = DEV[a.dev]
    os.makedirs(f'{HERE}/rec', exist_ok=True)
    name = os.path.splitext(os.path.basename(a.smf))[0]
    wav = f'{HERE}/rec/{name}_{a.dev}.wav'
    print('前:', alive(out, inp), '通の返事')
    r = subprocess.Popen([f'{R}/local/bin/audiorec', rec, str(a.secs + 6), wav], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.5)
    subprocess.run([f'{R}/local/bin/smfplay', out, a.smf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    n = alive(out, inp)
    r.wait()
    print('後:', n, '通の返事', '(生きている)' if n else '(返事なし = 固まった疑い)')
    print(wav)
