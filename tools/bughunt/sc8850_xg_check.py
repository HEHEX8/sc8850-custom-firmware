#!/usr/bin/env python3
"""XG-mode SysEx checks (bug hunt, round 66; docs/不具合候補.md #31-#34): boots the emulator, sends XG System On and one
XG message per case, and reads the result back from RAM (part / drum-setup / system structures, the GS parser's address
variable 0x1052af8) or from the voice pitch register. Each case says what the stock firmware does and what is expected;
--fix applies tools/custom/sc8850_bugfix.py first and expects the fixed behaviour.

    local/venv/bin/python tools/bughunt/sc8850_xg_check.py [--fix] [--wrap] [case ...]

Cases: part_bulk (#31: everything after Dry Level dropped), efx_bulk (#31: Chorus Type / returns dropped), ins_bulk (#31: a
message to 03 xx xx steps the GS address), drum_eq (#32: 30 rr 20 edits Pitch Coarse), drum_setup8 (#32: 38 rr xx writes
outside the 8 setups), partmode (#33: DRUMS1 follows Drum Setup 2), bank_stale (#34: Bank MSB alone does nothing, a later
Program Number of another part applies it), detune_lsb (#34: Detune LSB alone uses the buffered MSB); #34 is fixed by
tools/custom/sc8850_xgextra.py, checked with --fix --bridge. --wrap sends
1500 part bulks (about 36,000 dropped bytes): stock jumps to address 0 (CPU exceptions, no reply); fixed plays on.
"""
import argparse
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402
import sc8850_bugfix as BF  # noqa: E402

XG_ON = 'midi f0 43 10 4c 00 00 7e 00 f7'
PART_BASE, PART_SIZE, PMAP = 0x103b674, 0x450, [1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 10, 11, 12, 13, 14, 15]   # XG part nn -> part index
SETUP_BASE, SETUP_SIZE = 0x104d79c, 0x50c
SYS = 0x1000604
GS_ADDR = 0x1052af8
BULK = [0x02, 0, 0, 0, 0, 0, 1, 0, 0x42, 0x08, 0x0c, 0x50, 0x50, 0x30, 0x30, 0x0c, 0x6c, 0x7f, 0x50, 0x60, 0x30, 0x50, 0x50, 0x50,
        0x4a, 0x4a, 0x4a, 0x4a, 0x4a, 0x42, 0x40, 0x40, 0x0a, 0, 0, 0x42, 0x40, 0x40, 0x0a, 0, 0]
EFX = [0x01, 0x00, 0x46] + [0x40] * 9 + [0x40, 0x40, 0, 0] + [0x40] * 6 + [0] * 10 + [0x43, 0x00] + [0x40] * 10 + [0x50]


def xg(addr, data):
    return 'midi f0 43 10 4c ' + ' '.join('%02x' % b for b in list(addr) + list(data)) + ' f7'


def part(nn, off):
    return PART_BASE + PMAP[nn] * PART_SIZE + off


BRIDGE = False


def patch_lines(fix):
    if not fix:
        return []
    if BRIDGE:
        import sc8850_xgkeep as XK
        import sc8850_xgbridge as XB
        import sc8850_xgextra as XE
        return BF.script_lines() + XK.script_lines() + XB.script_lines() + XE.script_lines()   # XE: the #34 fix (with the bridge)
    return BF.script_lines()


def run(lines, fix, exc=False, snap=False):
    pre = patch_lines(fix)
    tr = tempfile.mktemp()
    r = subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(pre + lines) + '\n', text=True, capture_output=True,
                       env=dict(os.environ, XPTRACE_EXC='1'))
    peeks = {}
    for l in r.stdout.splitlines():
        if l.startswith('K '):
            peeks.setdefault(int(l.split()[1], 16), int(l.split()[2], 16))
    out = {'peeks': peeks, 'exc': sum(1 for l in r.stderr.splitlines() if l.startswith('X '))}
    if snap and os.path.exists(tr):
        pit = set()
        for l in open(tr):
            p = l.split()
            if p and p[0] == 'S' and int(p[8], 16) > 0:
                pit.add(int(p[5], 16))
        out['pitch'] = sorted(pit)
    if os.path.exists(tr):
        os.remove(tr)
    return out


def peek8(addrs):
    """peek16 reads a 16-bit word at an even address: ask for the word and pick the byte."""
    return [f'peek16 {a & ~1:x}' for a in addrs]


def byte(res, a):
    w = res['peeks'][a & ~1]
    return (w >> 8) if a % 2 == 0 else (w & 0xff)


def case_lines(msgs, addrs):
    return ['wait 16000', XG_ON, 'wait 16000'] + msgs + ['wait 6400'] + peek8(addrs) + [f'peek16 {GS_ADDR:x}']


CASES = {}


def case(name):
    def deco(f):
        CASES[name] = f
        return f
    return deco


@case('part_bulk')
def part_bulk(fix):
    a = [part(0, o) for o in (0x3a2, 0x3a4, 0x3aa, 0x3ab, 0x3ae, 0x3b2)]
    r = run(case_lines([xg([0x08, 0x00, 0x00], BULK)], a), fix)
    got = [byte(r, x) for x in a]
    want = [0x42, 0x50, 0x50, 0x60, 0x4a, 0x4a] if fix else [0x42, 0x50, 0x00, 0x28, 0x40, 0x40]
    return got == want and (BRIDGE or (r['peeks'][GS_ADDR] == 0x7f) == fix), f'note shift / volume / chorus / reverb / cutoff / release = {got}, GS address {r["peeks"][GS_ADDR]:04x}'


@case('efx_bulk')
def efx_bulk(fix):
    a = [SYS + o for o in (0x22, 0x26, 0x2a, 0x2c)]
    r = run(case_lines([xg([0x02, 0x01, 0x00], EFX)], a), fix)
    got = [byte(r, x) for x in a]
    want = [3, 0x7f, 5, 0x50] if fix else [3, 0x7f, 2, 0x40]
    return got == want, f'reverb type / time / chorus type / chorus level = {got}'


@case('ins_bulk')
def ins_bulk(fix):
    r = run(case_lines(['midi f0 43 10 4c 03 00 00 ' + ' '.join(['00'] * 32) + ' f7'], []), fix)
    return BRIDGE or (r['peeks'][GS_ADDR] == 0x7f) == fix, f'GS address after 32 bytes to 03 00 00: {r["peeks"][GS_ADDR]:04x} (untouched = 007f)'


@case('drum_eq')
def drum_eq(fix):
    a = [SETUP_BASE + 0x180 + 36]
    r = run(case_lines([xg([0x30, 0x24, 0x20], [0x7f])], a), fix)
    got = byte(r, a[0])
    return (got == 0x3c) == fix, f'Drum Setup 1 key 36 Pitch Coarse after EQ Bass Gain 127: {got:02x} (stock 7b, fixed 3c)'


@case('drum_setup8')
def drum_setup8(fix):
    a = [SETUP_BASE + 8 * SETUP_SIZE + 0x180 + 36]
    pre = run(['wait 16000', XG_ON, 'wait 16000'] + peek8(a), fix)
    r = run(case_lines([xg([0x38, 0x24, 0x00], [0x7f])], a), fix)
    return (byte(pre, a[0]) == byte(r, a[0])) == fix, f'byte past the drum setups {a[0]:x}: {byte(pre, a[0]):02x} -> {byte(r, a[0]):02x}'


@case('partmode')
def partmode(fix):
    res = []
    for setup in (0x30, 0x31):
        s = X.Script()
        s.lines += patch_lines(fix)
        s.wait(0.5)
        s.midi(bytes.fromhex('f0 43 10 4c 00 00 7e 00 f7'))
        s.wait(0.5)
        s.midi(bytes.fromhex('f0 43 10 4c 08 00 07 02 f7'))              # part 1: DRUMS1
        s.midi(bytes([0xf0, 0x43, 0x10, 0x4c, setup, 0x24, 0x00, 0x7f, 0xf7]))
        s.wait(0.1)
        s.snap(64)
        s.note(0, 36, 100, 0.25, 0.1, 'n')
        segs, _ = X.run(s)
        sn = segs['n']['snaps']
        res.append(max(int(r[1]) for v in sn.values() for r in v if r[4] > 0))
    high = [p > 0x38000 + 0x4000 for p in res]
    return high == ([True, False] if fix else [False, True]), f'pitch register with Drum Setup 1 / 2 edited: {[hex(p) for p in res]} (0x38000 = unchanged)'


@case('bank_stale')
def bank_stale(fix):
    a = [part(0, 0x0e), part(1, 0x0e)]
    r = run(case_lines([xg([0x08, 0x00, 0x01], [0x7f]), xg([0x08, 0x01, 0x03], [0x00])], a), fix)
    got = [byte(r, x) & 0x20 for x in a]
    want = [0, 0] if fix and BRIDGE else [0, 0x20]          # fixed only with the extras (--fix --bridge)
    return got == want, f'drum flag of part 1 / part 2 after MSB 127 to part 1 and Program 0 to part 2: {got} (no fix: [0, 32], fixed: [0, 0])'


@case('detune_lsb')
def detune_lsb(fix):
    a = [part(0, 0x3a3)]
    r = run(case_lines([xg([0x08, 0x00, 0x0a], [0x0c])], a), fix)
    got = byte(r, a[0])
    want = 0x8c if fix and BRIDGE else 0x0c
    return got == want, f'detune byte after LSB 12 alone: {got:02x} (0x80 = centre; no fix: 0c, the MSB nibble comes from the buffer; fixed: 8c)'


def wrap(fix):
    lines = ['wait 16000', XG_ON, 'wait 16000']
    for i in range(1500):
        lines += [xg([0x08, 0x00, 0x00], BULK), 'wait 160']
    lines += ['wait 16000', f'peek16 {GS_ADDR:x}']
    r = run(lines, fix)
    ok = (r['exc'] == 0) == fix
    return ok, f'CPU exceptions {r["exc"]}, GS address {r["peeks"].get(GS_ADDR, -1):04x}'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--fix', action='store_true')
    ap.add_argument('--wrap', action='store_true')
    ap.add_argument('--bridge', action='store_true', help='also apply the XG-keep relay and the XG -> GS bridge (tools/custom/sc8850_xgbridge.py)')
    ap.add_argument('cases', nargs='*')
    a = ap.parse_args()
    global BRIDGE
    BRIDGE = a.bridge
    names = a.cases or list(CASES)
    with ThreadPoolExecutor(6) as ex:
        results = list(ex.map(lambda n: CASES[n](a.fix), names))
    if a.wrap:
        names.append('wrap')
        results.append(wrap(a.fix))
    bad = 0
    for n, (ok, text) in zip(names, results):
        print(f'{"ok  " if ok else "FAIL"} {n:12s} {text}')
        bad += not ok
    print(f'{len(names) - bad} / {len(names)} as expected ({"fixed" if a.fix else "stock"} firmware)')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
