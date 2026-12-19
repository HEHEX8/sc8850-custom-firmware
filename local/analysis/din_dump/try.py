#!/usr/bin/env python3
"""DIN の起動 (背面のスイッチ MIDI) で、改造版の吸い出しの命令に返事が出るかをエミュで試す (2026-12-16)。

    local/venv/bin/python local/analysis/din_dump/try.py ROMS_DIR OUT

ROMS_DIR は G0007 の像を積んだ ROM の置き場 (install_video/work/roms_g0007)。内蔵 ROM の頭 4 通 (1 KiB) を頼み、
MIDI OUT (DIN、MO の行) と USB (MU の行) に何が出るかを数える。比べに USB の起動でも同じことをする。
"""
import importlib.util
import os
import subprocess
import sys

R = os.path.abspath(os.path.join(os.path.dirname(__file__), '../../..'))
sys.path.insert(0, os.path.join(R, 'tools'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

spec = importlib.util.spec_from_file_location('t', os.path.join(R, 'local/dist/g0007/sc8850_g0007.py'))
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)
roms, out = sys.argv[1], sys.argv[2]
os.makedirs(out, exist_ok=True)
req = t.dump_request(0, 0, 4).hex(' ')


def run(name, env, send):
    tr = os.path.join(out, name + '.trace')
    lines = ['wait 3200', 'midiout', send + ' ' + req if send == 'midi' else f'midip 0 {req}', 'wait 32000', 'midiout', 'wait 32000', 'midiout']
    subprocess.run([X.DRIVER, roms, X.WAVE, tr, '/dev/null'], input='\n'.join(lines) + '\n', text=True,
                   capture_output=True, env=dict(os.environ, **env))
    mo = [l for l in open(tr) if l.startswith('MO ')]
    mu = [l for l in open(tr) if l.startswith('MU ')]
    nmo = sum(len(l.split()) - 2 for l in mo)
    print(f'{name}: MIDI OUT (DIN) {nmo} バイト、USB {len(mu)} 通')
    for l in (mo + mu)[:4]:
        print('   ', l[:150].rstrip())


print('頼み:', req)
run('din_in1', {'XPTRACE_DIN': '1'}, 'midi')
run('din_in2', {'XPTRACE_DIN': '1', 'XPTRACE_SCIPORT': '1'}, 'midi')
run('usb', {}, 'midip')
