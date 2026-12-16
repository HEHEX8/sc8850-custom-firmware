#!/usr/bin/env python3
"""Records one LSP ring cell every sample on the module (round 89): five probe words at the end of the running program
store a tag to R[TAG] and the cell's value to R[TAG + 1] each pass; the custom firmware's LSPDUMP mode 2 (30 0C 02 tag)
polls host address 0 until it holds the tag, then reads descending addresses, one a sample, which follows that logical
cell as the ring turns: 512 consecutive samples of the value. The same probe runs in the emulator (its lsptrace gives the
value after the probe's load word). Prints both series' summary and writes them as JSON.

    local/venv/bin/python tools/firmware/sc8850_lsptrack.py OUT.json --efx-type 1107 --cell 77 [--slot 169] [--wait 12]
        [--image IMAGE.bin] [--tag-cell 5b] [--hw-only | --emu-only] [--src A|B]   (--src: the accumulator instead of a cell)

Needs Build 0044+ (LSPDUMP mode 2). The probe overwrites five words from --slot (default: the first free word after
the program) and R[TAG], R[TAG + 1] must be unused by the program (lsp_blockfix.py shows the free ring runs).
"""
import argparse
import json
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import sc8850_usbflash_send as H  # noqa: E402
import sc8850_lspdump as D  # noqa: E402
import sc8850_lspprobe as P  # noqa: E402

TAG_WORD = P.imm(4, 0x7f, 'A', True)      # A = 127 << 15 = 4161536
TAG = 0x7f << 15


def probe(cell, src, tag_cell):
    """A = tag; A = R[cell] (or the accumulator src); -; R[tag] <- A (tag); R[tag + 1] <- A (value)"""
    load = P.mac(cell, 0x20, 'A', True, None, shift5=True) if src is None else 0
    second = P.store(tag_cell + 1, src) if src else P.store(tag_cell + 1)
    return [TAG_WORD, load, 0, P.store(tag_cell), second]


def setup_msgs(a):
    class Args:
        efx_type, wait, no_notes, seed = a.efx_type, a.wait, a.no_notes, a.seed
    return D.setup(Args)


def kick_msgs(v):
    """stop the LSP, every ring cell = v, run (all cells equal: the ring rotation does not matter, so the hardware and
    the emulator start the program from the very same state; round 90)"""
    return [bytes.fromhex(m) for m in D.S._lspwrite([(0x3fff, 0x1001)] + [(c, v & 0xffffff) for c in range(0x80)] +
                                                    [(0x3fff, 0x0001)])]


def run_hw(a, probes, slot):
    """probes: [(name, words)], recorded one after the other in one run (the same settled state)"""
    args = setup_msgs(a)
    subprocess.run([H.SYSEXIO, H.PORT] + args + ['listen:0.1'], capture_output=True)
    out = {}
    for name, words in probes:
        if words:
            items = [(0x80 + slot + k, w) for k, w in enumerate(words)]
            H.talk([H.dt1(P.LSPWRITE, b''.join(H.sept(x, 2) + H.sept(w, 4) for x, w in items))], listen=0.3)
        if a.kick is not None:
            H.talk(kick_msgs(a.kick), listen=0.0)
        time.sleep(a.settle)
        H.talk([H.dt1(D.LSPDUMP, bytes([2]) + H.sept(TAG, 5))], listen=0.6)
        vals = []
        n = 513
        for i in range(0, n, 64):
            vals += D.P.peek_values(H.talk(D.peeks(n)[i // 4:(i + 64) // 4], listen=0.5)) or []
        if len(vals) != n:
            sys.exit(f'read {len(vals)} of {n}')
        out[name] = ([P.sx(v) for v in vals[:512]], vals[512])
    H.talk([D.gs(0x40007f, [0])], listen=0.3)
    return out


def run_emu(a, probes, slot):
    import xp_probe as X
    import sc8850_bench as B
    roms = B.emu_roms(a.image)
    d = os.path.dirname(roms)
    lines = ['wait 320000'] + D.S.emu_lines(setup_msgs(a), 'midip 0')
    for i, (name, words) in enumerate(probes):
        lines += [f'lspwrite {0x80 + slot + k:x} {w:x}' for k, w in enumerate(words)]
        if a.kick is not None:          # the same messages as the hardware gets, then a long trace to find its window in
            lines += ['wait 9600'] + D.S.emu_lines([m.hex(' ') for m in kick_msgs(a.kick)], 'midip 0')
            lines += [f'lsptrace {d}/tr{i}.txt {int((a.settle + 1.5) * 32000)}', f'wait {int((a.settle + 1.6) * 32000)}']
            continue
        lines += [f'wait {int(a.settle * 32000)}', f'lsptrace {d}/tr{i}.txt 520', 'wait 600']
    subprocess.run([X.DRIVER, roms, X.WAVE, os.path.join(d, 't')], input='\n'.join(lines) + '\n', text=True, capture_output=True)
    pc = 0x80 + (int(a.emu_pc, 16) if a.emu_pc else slot + 1)
    out = {}
    for i, (name, words) in enumerate(probes):
        v = []
        for l in open(os.path.join(d, f'tr{i}.txt')):
            ps, p, av, bv, e = l.split()
            if int(p, 16) == pc:
                v.append(int(bv if a.src == 'B' else av))
        out[name] = v if a.kick is not None else v[:512]
    return out


def summary(v):
    import numpy as np
    x = np.array(v, dtype=float)
    d = np.diff(x)
    steps = np.nonzero(d)[0]
    return dict(n=len(v), min=int(x.min()), max=int(x.max()), mean=round(float(x.mean()), 1), changes=int(len(steps)),
                first=v[:24])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('out')
    ap.add_argument('--efx-type', required=True)
    ap.add_argument('--seed', type=int, default=0, help='stimulus variant 0-11 (tools/common/sc8850_stimulus.py)')
    ap.add_argument('--cell', help='ring offset(s) (hex, comma-separated) to record, one after the other in the same run')
    ap.add_argument('--src', choices=['A', 'B'], help='record the accumulator (its history) instead of a cell')
    ap.add_argument('--slot', help='first probe word (hex program slot); default: after the program')
    ap.add_argument('--tag-cell', default='5b')
    ap.add_argument('--wait', type=float, default=12, help='seconds after the chord before the probe goes in')
    ap.add_argument('--settle', type=float, default=1.0, help='seconds between the probe and the recording')
    ap.add_argument('--image', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'local', 'builds', 'build44', 'R01678145_custom_b0044.bin'))
    ap.add_argument('--tag-value', help='no probe words: track the cell after the one holding this value (hex, 24-bit) on the hardware')
    ap.add_argument('--emu-pc', help='with --tag-value: the emulator records A after this program slot (hex) instead (lsptrace)')
    ap.add_argument('--no-notes', action='store_true', help='the effect set up without the chord')
    ap.add_argument('--kick', type=int, help='after the probe goes in: stop the LSP, every ring cell = KICK, run (deterministic start)')
    ap.add_argument('--hw-only', action='store_true')
    ap.add_argument('--emu-only', action='store_true')
    a = ap.parse_args()
    import lsp_blockfix as B
    t = int(a.efx_type, 16)
    prog = next(p['program'] for p in json.load(open(os.path.join(B.LSPDIR, 'index.json')))['programs']
                for u in p['usedBy'] if u['type'] == '%04x' % t)
    pw = next(w for k, _, w in B.programs() if k == prog)
    slot = B.BASE + len(pw) if a.slot is None else int(a.slot, 16)
    stock = [0] * B.BASE + list(pw) + [0] * (B.LAST + 1 - B.BASE - len(pw))
    cells = a.cell.split(',') if a.cell else ['']
    if a.tag_value:
        global TAG
        TAG = int(a.tag_value, 16) & 0xffffff
        probes = [('tagged', [])]
    else:
        probes = [(c or a.src, probe(int(c, 16) if c else 0, a.src, int(a.tag_cell, 16))) for c in cells]
        # the probe may sit in zero words that carry ERAM address digits (ii bits 0-2, a window before a read / write):
        # keep them so the program's ERAM addresses do not move (round 90, GTR Multi 3 has no other 5-word room)
        for k in range(5):
            if slot + k <= B.LAST:
                assert stock[slot + k] & 0xf8ffff == 0, f'slot {slot + k:#x} holds a program word'
        probes = [(n, [w | (stock[slot + k] & 0x070000 if slot + k <= B.LAST else 0) for k, w in enumerate(ws)])
                  for n, ws in probes]
    res = dict(efx_type=a.efx_type, cells=cells, src=a.src, slot=slot, wait=a.wait, hw={}, emu={})
    hw = run_hw(a, probes, slot) if not a.emu_only else {}
    emu = run_emu(a, probes, slot) if not a.hw_only else {}
    for name, _ in probes:
        if name in hw:
            v, polls = hw[name]
            res['hw'][name] = v
            print(f'hw  [{name}]', 'tag found' if polls else 'TAG NOT FOUND', summary(v))
        if name in emu:
            res['emu'][name] = emu[name]
            print(f'emu [{name}]', summary(emu[name]))
    json.dump(res, open(a.out, 'w'))


if __name__ == '__main__':
    main()
