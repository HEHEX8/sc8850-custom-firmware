#!/usr/bin/env python3
"""実機のインサーション・エフェクトの DSP (LSP) を読む: 改造ファームの命令 30 0C が、LSP のホストの空間
0x000-0x1ff (リング 0x00-0x7f、プログラム 0x80-0x1ff) をホストの口から割り込みを止めて DRAM へ写し、peek
(30 0A) で読み戻す。先に任意の準備 (EFX の種類、和音と待ち): tools/common/sc8850_stimulus.py の共通の刺激。
ホストの像を 24 ビットのビッグ・エンディアンの語で書く (xptrace の 'dumplsp' の形。tools/dsp/lsp_dis.py が読む)。

    local/venv/bin/python tools/firmware/sc8850_lspdump.py hw OUT.bin [--efx-type 0406 --wait 20] [--ring]
    local/venv/bin/python tools/firmware/sc8850_lspdump.py emu OUT.bin --image IMAGE.bin [--efx-type 0406 --wait 20]

命令 30 0C が要る (tools/custom/sc8850_usbflash.py、第 85 回)。読みの経路 (ホストのレジスター 9 / 8 に読みの番地、
2 / 1 / 0 にデータ) はエミュの模型のもの。純正のファームは LSP に書くだけ。
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402
import sc8850_xpprobe as P  # noqa: E402
from sc8850_usbflash import LSP_DUMP  # noqa: E402
import sc8850_stimulus as S  # noqa: E402

LSPDUMP = 12


def gs(addr, data):
    body = [(addr >> 16) & 0x7f, (addr >> 8) & 0x7f, addr & 0x7f] + data
    return bytes([0xF0, 0x41, 0x10, 0x42, 0x12] + body + [(-sum(body)) & 0x7f, 0xF7])


def setup(a):
    """sysexio の字句: 共通の刺激 (tools/common/sc8850_stimulus.py、実機とエミュで同じ)、
    その後に待ち"""
    if a.efx_type is None:
        return []
    return S.efx_tail(efx_type=int(a.efx_type, 16), seed=getattr(a, 'seed', 0), notes=not a.no_notes) + \
        [f'wait:{int(a.wait * 1000)}']


def peeks(n):
    return [P.peek_message([(4, LSP_DUMP + 4 * i) for i in range(k, min(k + 4, n))]) for k in range(0, n, 4)]


def run_hw(a, n):
    args = setup(a)
    if args:
        subprocess.run([H.SYSEXIO, H.PORT] + args + ['listen:0.1'], capture_output=True)
    H.talk([H.dt1(LSPDUMP, b'\x01' if a.sweep else b'')], listen=0.5)
    vals = []
    for i in range(0, n, 64):
        vals += P.peek_values(H.talk(peeks(n)[i // 4:(i + 64) // 4], listen=0.5)) or []
    return vals


def run_emu(a, n):
    import xp_probe as X
    import sc8850_bench as B
    roms = B.emu_roms(a.image)
    lines = ['wait 320000'] + S.emu_lines(setup(a), 'midip 0')
    cmd = H.dt1(LSPDUMP, bytes([1]) if a.sweep else b'')
    lines += [f'midip 0 {cmd.hex(" ")}', 'wait 32000']
    lines += sum([[f'midip 0 {m.hex(" ")}', 'wait 1600'] for m in peeks(n)], []) + ['wait 3200', 'midiout']
    tr = os.path.join(os.path.dirname(roms), 'xp.trace')
    subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    return P.peek_values(H.replies(l for l in open(tr) if l.startswith('MU'))) or []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hw', 'emu'])
    ap.add_argument('out')
    ap.add_argument('--image')
    ap.add_argument('--efx-type')
    ap.add_argument('--wait', type=float, default=20)
    ap.add_argument('--no-notes', action='store_true', help='EFX は置くが、和音は鳴らさない')
    ap.add_argument('--ring', action='store_true', help='リングだけ (ホスト 0x00-0x7f)')
    ap.add_argument('--sweep', action='store_true', help='ホストの番地 0 を 512 回読む (1 標本に 1 回: リングのずれが順に出る)')
    a = ap.parse_args()
    n = 0x80 if a.ring and not a.sweep else 0x200
    vals = run_hw(a, n) if a.mode == 'hw' else run_emu(a, n)
    if len(vals) != n:
        sys.exit(f'{n} 語のうち {len(vals)} 語しか取れない')
    if a.sweep:
        with open(a.out, 'w') as f:
            f.write('\n'.join(str(v - (1 << 24) if v & 0x800000 else v & 0xffffff) for v in vals) + '\n')
        print(f'{a.out}: 番地 0 を {n} 回読んだ')
        return
    with open(a.out, 'wb') as f:
        for v in vals + [0] * (0x200 - n):
            f.write((v & 0xffffff).to_bytes(3, 'big'))
    print(f'{a.out}: {n} 語')


if __name__ == '__main__':
    main()
