#!/usr/bin/env python3
"""導入の動画のために、エミュで純正の本体に改造版のアップデーターを流し、液晶の絵を撮る (2026-12-16)。

    local/venv/bin/python local/analysis/install_video/emu_capture.py UPDATER_DIR OUT

撮るもの (OUT の下、PBM):
  ver_stock/boot_NNN.pbm   純正の版の画面 ([F3] + PART [◀] + [DEC] を押したまま電源)
  upd/NNNN.pbm             Program Updater ([F2][EDIT][EXIT][MUTE] を押したまま電源) に流す間、1 秒ごと
  boot/NNN.pbm             書き込みのあとの電源の入れ直しから 10 秒、50 ms ごと (起動のロゴと改造版の画面)
  ver_new/NNN.pbm          もう一度、版の画面のボタンを押したまま電源を入れ直す
  times.txt                upd の各枚の、流し始めからの秒と、その時に流していたファイル
"""
import glob
import os
import subprocess
import sys

R = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..'))
sys.path.insert(0, os.path.join(R, 'tools'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
from sc8850_updater_emu import smf_lines, BTN  # noqa: E402

SR = 32000


def bitmap(*keys):
    return '%x' % sum(1 << BTN[k] for k in keys)


def run(lines, env, out):
    env = dict(os.environ, **env)
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(out, 'trace'), os.path.join(out, 'audio.raw')],
                       input='\n'.join(lines) + '\n', text=True, capture_output=True, env=env)
    if r.returncode:
        print(r.stderr[-2000:])
    for f in ('trace', 'audio.raw'):                  # 計測の出力は要らない
        p = os.path.join(out, f)
        if os.path.exists(p):
            os.remove(p)


def frames(prefix, n, step):
    """step サンプルごとに n 枚"""
    out = []
    for i in range(n):
        out += [f'wait {step}', f'lcd {prefix}{i:03d}.pbm']
    return out


def main():
    upd, out = sys.argv[1], os.path.abspath(sys.argv[2])
    for d in ('ver_stock', 'upd', 'boot', 'ver_new'):
        os.makedirs(os.path.join(out, d), exist_ok=True)

    # 1. 純正の版の画面
    VER = {'XPTRACE_DIN': '1', 'XPTRACE_BOOTSCAN': '1', 'XPTRACE_BOOTALL': '1', 'XPTRACE_BOOTBUTTONS': bitmap('F3', 'PartLeft', 'Dec')}
    run(frames(f'{out}/ver_stock/', 60, 1600), VER, out)
    if len(sys.argv) > 4 and sys.argv[3] == '--ver-new':     # 書き込んだあとの像 (ROM の置き場を差し替えて) の版の画面
        os.makedirs(os.path.join(out, 'ver_g0007'), exist_ok=True)
        X.ROMS = sys.argv[4]
        run(frames(f'{out}/ver_g0007/', 60, 1600), VER, out)
        return

    if len(sys.argv) > 3 and sys.argv[3] == '--ver-only':
        return
    # 2. 改造版のアップデーターを DIN (MIDI IN 2) で流す。1 秒ごとに液晶を撮る
    lines = []
    t = 0                                              # 流し始めからのサンプル
    shot = 0
    times = []

    def add(src_lines, name):
        nonlocal t, shot
        for l in src_lines:
            if l.startswith('wait '):
                n = int(l.split()[1])
                while n > 0:
                    nxt = (shot + 1) * SR - t          # 次に撮る時刻まで
                    k = min(n, nxt)
                    lines.append(f'wait {k}')
                    t += k
                    n -= k
                    if t >= (shot + 1) * SR:
                        shot += 1
                        lines.append(f'lcd {out}/upd/{shot:04d}.pbm')
                        times.append(f'{shot:04d} {t / SR:.1f} {name}')
            else:
                lines.append(l)

    add(['wait 64000'], '待ち (パスワードの画面)')
    add(smf_lines(os.path.join(upd, 'erase.mid')) + ['wait 96000'], 'erase.mid')
    for f in sorted(glob.glob(os.path.join(upd, 'p*.mid'))):
        add(smf_lines(f) + ['wait 3200'], os.path.basename(f))
    add(['wait 320000'], '待ち (終わり)')
    lines += [f'dumpflash prog {out}/flash.bin']
    # 3. 電源の入れ直し: 起動のロゴと改造版の画面
    lines += ['reboot'] + frames(f'{out}/boot/', 200, 1600)
    # 4. 版の画面のボタンを押したまま、もう一度入れ直す
    lines += [f'button {BTN[k]} 1' for k in ('F3', 'PartLeft', 'Dec')] + ['reboot']
    lines += frames(f'{out}/ver_new/', 60, 1600)
    lines += [f'button {BTN[k]} 0' for k in ('F3', 'PartLeft', 'Dec')] + frames(f'{out}/ver_new/r', 40, 1600)
    run(lines, {'XPTRACE_DIN': '1', 'XPTRACE_SCIPORT': '1', 'XPTRACE_BOOTSCAN': '1', 'XPTRACE_BOOTALL': '1',
                'XPTRACE_BOOTBUTTONS': bitmap('F2', 'Edit', 'Exit', 'Mute')}, out)
    open(os.path.join(out, 'times.txt'), 'w').write('\n'.join(times) + '\n')
    print(f'upd {shot} 枚 ({t / SR:.0f} 秒)')


if __name__ == '__main__':
    main()
