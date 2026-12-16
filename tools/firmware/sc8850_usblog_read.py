#!/usr/bin/env python3
"""調べる版 (tools/custom/sc8850_usblog.py) の記録を PEEK (30 0A) で読んで並べる: 時刻 (起動からの ms)・種類・値。

    local/venv/bin/python tools/firmware/sc8850_usblog_read.py hw
    local/venv/bin/python tools/firmware/sc8850_usblog_read.py emu IMAGE.bin [--reset]   (--reset: 起動の後に 30 07 で再起動してから読む)
"""
import argparse
import os
import subprocess
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402
import sc8850_xpprobe as P  # noqa: E402
import sc8850_usblog as L  # noqa: E402

KINDS = {1: '事象', 2: '挨拶', 3: '送り込みの結果'}
NAMES = {(1, 0x00): 'On Line', (1, 0x01): 'Off Line', (2, 0xfd): '今のプログラムのまま', (2, 0xfe): '送ってほしい',
         (3, 0): '送らなかった', (3, 1): '済んだ'}


def peeks(addrs):
    return [P.peek_message([(4, a) for a in addrs[k:k + 4]]) for k in range(0, len(addrs), 4)]


def entries_addrs(n):
    return sum([[L.RING + 16 + 8 * i, L.RING + 20 + 8 * i] for i in range(n)], [])


def show(count, vals):
    print('件数', count)
    for i in range(len(vals) // 2):
        t, kv = vals[2 * i], vals[2 * i + 1]
        kind, v = kv >> 24, (kv >> 16) & 0xff
        print(f'{t:8d} ms  {KINDS.get(kind, kind)}  {v:#04x}  {NAMES.get((kind, v), "")}')


def hw():
    count = P.peek_values(H.talk(peeks([L.RING]), listen=0.5))[0]
    n = min(count, 64)
    vals = []
    msgs = peeks(entries_addrs(n))
    for k in range(0, len(msgs), 8):
        vals += P.peek_values(H.talk(msgs[k:k + 8], listen=0.5, gap_ms=30)) or []
    show(count, vals)


def emu(image, reset):
    import xp_probe as X
    import sc8850_bench as B
    roms = B.emu_roms(image)
    lines = ['wait 320000']
    if reset:
        lines += [f'midip 0 {H.dt1(7).hex(" ")}', 'wait 320000']
    n = 32
    lines += sum([[f'midip 0 {m.hex(" ")}', 'wait 1600'] for m in peeks([L.RING] + entries_addrs(n))], []) + ['wait 3200', 'midiout']
    tr = os.path.join(os.path.dirname(roms), 'xp.trace')
    subprocess.run([X.DRIVER, roms, X.WAVE, tr], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    vals = P.peek_values(H.replies(l for l in open(tr) if l.startswith('MU'))) or []
    if not vals:
        sys.exit('返事なし')
    show(vals[0], vals[1:1 + 2 * min(vals[0], n)])


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('mode', choices=['hw', 'emu'])
    ap.add_argument('image', nargs='?')
    ap.add_argument('--reset', action='store_true')
    a = ap.parse_args()
    hw() if a.mode == 'hw' else emu(a.image, a.reset)
