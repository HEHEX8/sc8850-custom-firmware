#!/usr/bin/env python3
"""XG のヴァリエーションで「同じ値になった種類」が中で同じ効果かを、パラメーターを変えて確かめる SMF と測る道具 (2026-10-25)。

パラメーターの並びは MU2000 取扱説明書 2 の種類ごとの表。XG System On のあと、ヴァリエーションは INSERTION 接続でパート 1 に挿したまま、
種類ごとに「既定値」と「パラメーター 1 を変えた」の 2 回を鳴らす (種類を選ぶと既定値が入るので、変えるときは選び直してから送る)。
  delay  (DELAY L,C,R / DELAY L,R / ECHO / CROSS DELAY / KARAOKE 1〜3): CleanGtr の短い音 1 つ → こだまの時間を左右別に測る。
         変える: P1 = 6000 (600.0 ms: L,C,R・L,R・ECHO は Lch、CROSS は L→R)、KARAOKE は P1 = 127 (400 ms)
  chorus (NO EFFECT = 基準、CHORUS1〜4、GM CHORUS 1〜4、FB CHORUS、CELESTE1〜4、SYMPHONIC): DrawOrgn の伸ばした音 → 音量のうねりの速さ。変える: P1 (LFO の速さ) = 40
  reverb (HALL1 / 2 / M / L、ROOM1〜3 / S / M / L、STAGE1 / 2): ピアノの短い和音 → 余韻が 20 dB 下がるまでの時間。変える: P1 (リバーブ時間) = 0 (0.3 s)

    local/venv/bin/python tools/hwtest/make_xg_var_param_probe.py [出力フォルダー]          (既定 local/hwtest/xg_probe)
    local/venv/bin/python tools/hwtest/make_xg_var_param_probe.py --measure 録音.wav ...    (名前の xgvarp_<グループ> で引く)
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import make_std_tests as M  # noqa: E402

GROUPS = {
    'delay': dict(step=3.2, types=[(0x05, 0x00, 'DELAY L,C,R', 6000), (0x06, 0x00, 'DELAY L,R', 6000), (0x07, 0x00, 'ECHO', 6000),
                                   (0x08, 0x00, 'CROSS DELAY', 6000), (0x14, 0x00, 'KARAOKE 1', 127), (0x14, 0x01, 'KARAOKE 2', 127),
                                   (0x14, 0x02, 'KARAOKE 3', 127)]),
    'chorus': dict(step=3.0, types=[(0x00, 0x00, 'NO EFFECT', 40)] + [(0x41, l, n, 40) for l, n in ((0x00, 'CHORUS1'), (0x01, 'CHORUS2'), (0x02, 'CHORUS3'), (0x08, 'CHORUS4'),
                                                                   (0x03, 'GM CHORUS 1'), (0x04, 'GM CHORUS 2'), (0x05, 'GM CHORUS 3'),
                                                                   (0x06, 'GM CHORUS 4'), (0x07, 'FB CHORUS'))]
                    + [(0x42, l, n, 40) for l, n in ((0x00, 'CELESTE1'), (0x01, 'CELESTE2'), (0x02, 'CELESTE3'), (0x08, 'CELESTE4'))]
                    + [(0x44, 0x00, 'SYMPHONIC', 40)]),
    'reverb': dict(step=4.0, types=[(0x01, l, n, 0) for l, n in ((0x00, 'HALL1'), (0x01, 'HALL2'), (0x06, 'HALL M'), (0x07, 'HALL L'))]
                    + [(0x02, l, n, 0) for l, n in ((0x00, 'ROOM1'), (0x01, 'ROOM2'), (0x02, 'ROOM3'), (0x05, 'ROOM S'), (0x06, 'ROOM M'), (0x07, 'ROOM L'))]
                    + [(0x03, 0x00, 'STAGE1', 0), (0x03, 0x01, 'STAGE2', 0)]),
}
VOICE = {'delay': M.CLEAN_GT, 'chorus': 16, 'reverb': 0}      # chorus は DrawOrgn (Flute は音色自体のビブラートを拾った)


def xg(*b):
    return M.xg(b[:3], b[3:])


def play(s, group, t):
    if group == 'delay':
        s.note(t, 0, 72, 0.06, 110)
    elif group == 'chorus':
        s.note(t, 0, 72, 1.6)
    else:
        for k in (60, 64, 67):
            s.note(t, 0, k, 0.1)


def build(group):
    g = GROUPS[group]
    s = M.Song(f'xgvarp_{group}', f'XG variation param probe {group}')
    s.add(0.0, M.XG_ON)
    s.pc(0.5, 0, VOICE[group], msb=0, lsb=0)
    s.add(0.6, xg(2, 1, 0x5A, 0))
    s.add(0.62, xg(2, 1, 0x5B, 0))
    t = 2.0
    for msb, lsb, name, val in g['types']:
        for changed in (False, True):
            # 03-SC-R5 は種類を切り替えると挿したパートが 0.2〜0.4 秒黙る。選んでから 0.6 秒後にパラメーター、さらに 0.7 秒後に鳴らす
            s.add(t - 1.2, xg(2, 1, 0x40, msb, lsb))
            if changed:
                s.add(t - 0.6, xg(2, 1, 0x42, val >> 7, val & 0x7F))
            s.section(t, f'{name} {"P1=" + str(val) if changed else "default"}', '', '', '')
            play(s, group, t + 0.1)
            t += g['step']
    s.add(t, [0xB0, 121, 0])
    return s


def measure(paths):
    import numpy as np
    import scipy.io.wavfile as wf
    import scipy.signal as ss
    for path in paths:
        group = os.path.basename(path).split('_')[1].split('.')[0]
        s, step = build(group), GROUPS[group]['step']
        sr, x = wf.read(path)
        x = x.astype(np.float64)
        env = np.convolve(np.abs(x.mean(1)), np.ones(64) / 64, 'same')
        off = np.argmax(env > 10 ** (-60 / 20)) / sr - 2.1
        print(f'== {os.path.basename(path)} (時刻のずれ {off:+.3f} 秒)')

        def seg(a, b):
            return x[max(int((a + off) * sr), 0):int((b + off) * sr)]

        for t, name, *_ in s.sections:
            if group == 'delay':
                out = []
                for c, lab in ((0, 'L'), (1, 'R')):
                    v = seg(t + 0.1, t + step - 0.05)[:, c]
                    e = np.convolve(np.abs(v), np.ones(160) / 160, 'same')      # 5 ms の包絡
                    ed = 20 * np.log10(e + 1e-12)
                    top = ed[:int(0.05 * sr)].max()
                    # 直接音のあと 40 ms から先で、直接音から 30 dB 以内の山 (山どうしは 60 ms 以上離す)
                    pk, _ = ss.find_peaks(ed, height=top - 30, distance=int(0.06 * sr))
                    pk = [p for p in pk if p > int(0.04 * sr)]
                    out.append(f'{lab}: ' + (' '.join(f'{p / sr * 1000:.0f}({ed[p] - top:+.0f})' for p in pk[:4]) or '—'))
                print(f'  {name:26s} こだま ms(直接音との差 dB)  {out[0]:36s} {out[1]}')
            elif group == 'chorus':
                v = seg(t + 0.5, t + 1.6).mean(1)
                k = int(0.005 * sr)
                e = np.array([np.sqrt((v[i:i + k] ** 2).mean()) for i in range(0, len(v) - k, k)])
                e = 20 * np.log10(e + 1e-12)
                e = e - e.mean()
                sp = np.abs(np.fft.rfft(e * np.hanning(len(e)), 4096))
                f = np.fft.rfftfreq(4096, 0.005)
                band = (f > 0.2) & (f < 12)
                fp = f[band][np.argmax(sp[band])]
                print(f'  {name:26s} うねりの速さ {fp:5.2f} Hz  揺れの大きさ {np.std(e):.2f} dB')
            else:
                v = seg(t + 0.1, t + step - 0.05).mean(1)
                k = int(0.01 * sr)
                e = 20 * np.log10(np.array([np.sqrt((v[i:i + k] ** 2).mean()) for i in range(0, len(v) - k, k)]) + 1e-12)
                ref = e[int(0.15 / 0.01)]                       # 和音を止めた直後 (0.15 秒)
                after = np.where(e[15:] < ref - 20)[0]
                t20 = (after[0] + 15) * 0.01 - 0.15 if len(after) else float('nan')
                print(f'  {name:26s} 止めた直後 {ref:6.1f} dB、20 dB 下がるまで {t20:5.2f} s、1 秒後 {e[min(115, len(e) - 1)]:6.1f} dB')


def main():
    if len(sys.argv) > 1 and sys.argv[1] == '--measure':
        measure(sys.argv[2:])
        return
    outdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(M.ROOT, 'local', 'hwtest', 'xg_probe')
    os.makedirs(outdir, exist_ok=True)
    for g in GROUPS:
        s = build(g)
        with open(os.path.join(outdir, f'{s.name}.mid'), 'wb') as f:
            f.write(s.smf())
    print('成功')


if __name__ == '__main__':
    main()
