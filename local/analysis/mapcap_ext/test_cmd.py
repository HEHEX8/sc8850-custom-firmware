#!/usr/bin/env python3
"""独自の SysEx 30 11 00 v (ALL の INST MAP を外から) をエミュで確かめる (第 117 回)。
SC8850_ROMS に 0152 以降の像。各場面で、全 64 パートの TONE MAP-0 (+0x416) の値の集まり、カーソル 0x105f1ba、返事 (MIDI OUT) を出す。
音: 最後に A01 へ CC#0 = 0 / CC#32 = 4 / PC 0 の鍵 60 を鳴らし、CC#32 = 1 (SC-55) と CC#32 = 4 (上限なし) の音と比べる。
    SC8850_ROMS=... local/venv/bin/python local/analysis/mapcap_ext/test_cmd.py"""
import collections, os, struct, subprocess, sys, tempfile
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'tools', 'common')); sys.path.insert(0, os.path.join(HERE, '..', '..', '..', 'tools'))
import xp_probe as X
def roland(model, addr, data, dev=0x10):
    body = list(addr) + list(data); s = (128 - sum(body) % 128) % 128
    return f'f0 41 {dev:02x} {model:02x} 12 ' + ' '.join('%02x' % b for b in body + [s]) + ' f7'
GSRESET = roland(0x42, [0x40, 0x00, 0x7f], [0x00])
def mapset(*v): return roland(0x45, [0x30, 0x11, 0x00], list(v))
W = 'wait 16000'
NOTE = lambda lsb: ['midi b0 00 00', f'midi b0 20 {lsb:02x}', 'midi c0 00', 'wait 3200', 'midi 90 3c 64', 'wait 16000', 'midi 80 3c 00', 'wait 8000']
def run(lines):
    tmp = tempfile.mkdtemp(); ram = os.path.join(tmp, 'ram.bin'); raw = os.path.join(tmp, 'a.raw')
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't'), raw],
                       input='\n'.join(['writes 0', 'wait 3200'] + lines + [f'dumpram {ram}', 'midiout']) + '\n', text=True, capture_output=True)
    m = open(ram, 'rb').read()
    base = struct.unpack('>I', m[0x52850:0x52854])[0] - 0x01000000
    maps = collections.Counter(m[base + 0x450 * i + 0x416] for i in range(64))
    cur = struct.unpack('>H', m[0x5f1ba:0x5f1bc])[0]
    replies = [l for l in (r.stdout + open(os.path.join(tmp, 't')).read() if os.path.exists(os.path.join(tmp, 't')) else r.stdout).splitlines() if ' 30 7f 11' in l.lower() or '307f11' in l.lower()]
    a = np.fromfile(raw, np.float32).reshape(-1, 2) if os.path.exists(raw) else None
    return dict(maps), cur, replies, a
if __name__ == '__main__':
    for name, lines in [
        ('問い合わせだけ (データなし)', [f'midi {GSRESET}', W, f'midi {mapset()}', W]),
        ('v = 1 (SC-55)', [f'midi {GSRESET}', W, f'midi {mapset(1)}', W]),
        ('v = 1 のあと GS リセット', [f'midi {GSRESET}', W, f'midi {mapset(1)}', W, f'midi {GSRESET}', W]),
        ('v = 1 → v = 4 (戻す)', [f'midi {GSRESET}', W, f'midi {mapset(1)}', W, f'midi {mapset(4)}', W]),
        ('v = 9 (範囲外、変えない)', [f'midi {GSRESET}', W, f'midi {mapset(9)}', W]),
        ('ポート B から v = 3', [f'midi {GSRESET}', W, f'midip 1 {mapset(3)}', W]),
    ]:
        maps, cur, rep, _ = run(lines)
        print(f'{name:28s} MAP-0 の集まり {maps}  カーソル {cur}  返事 {rep[-1:] if rep else "なし"}')
    # 音
    _, _, _, a_cap = run([f'midi {GSRESET}', W, f'midi {mapset(1)}', W] + NOTE(4))
    _, _, _, a_55 = run([f'midi {GSRESET}', W] + NOTE(1))
    _, _, _, a_88 = run([f'midi {GSRESET}', W] + NOTE(4))
    seg = lambda a: a[-int(1.0 * 32000):]
    def diff(x, y):
        x, y = seg(x).astype(float), seg(y).astype(float); return 20 * np.log10(np.sqrt(((x - y) ** 2).mean()) / (np.sqrt((y ** 2).mean()) + 1e-20) + 1e-12)
    print(f'音: 上限 SC-55 + CC#32=4 と CC#32=1 の差 {diff(a_cap, a_55):.1f} dB、CC#32=4 (上限なし) との差 {diff(a_cap, a_88):.1f} dB (CC#32=1 と =4 の差 {diff(a_55, a_88):.1f} dB)')
