"""Coverage workloads for the SC-8850 firmware: each job boots the board with read and code traces on."""
import sys, json, os, subprocess, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X
MAPS = json.load(open('local/definitions/sc8850_maps_all.json'))['maps']
KITS = json.load(open('local/definitions/sc8850_kits_all.json'))['kits']
PIDS = json.load(open('local/definitions/rom_param_ids.json'))
EFX = json.load(open('local/definitions/sc8850_efx.json'))
gs = X.gs
def sx(b): return bytes(b)
BTN = {n: i for i, n in enumerate('Edit PartLeft PartRight Drum Variation Instrument Effects Exit Enter Shift Solo '
                                      'Mute Dec Inc F1 F2 F3 F4 InstMap ValuePush PreviewPush'.split())}
def base():
    # traces run from power-on (XPTRACE_COVER=1, set in run()); the script must not clear them
    s = X.Script(); s.lines.append('writes 0'); s.wait(2.0); s.reset(); return s
def press(s, *names, hold=0.1, after=0.3):
    for n in names: s.lines.append(f'button {BTN[n]} 1'); s.wait(0.05)
    s.wait(hold)
    for n in reversed(names): s.lines.append(f'button {BTN[n]} 0')
    s.wait(after)
def panel():
    s = base()
    # demo: SHIFT+EDIT, then each song (encoder) with ENTER, ENTER; songs run to the end
    for song, length in ((0, 120), (1, 140), (2, 62)):
        press(s, 'Shift', 'Edit'); s.lines.append(f'encoder {song}'); s.wait(0.2)
        press(s, 'Enter'); press(s, 'Enter'); s.wait(length); press(s, 'Exit'); press(s, 'Exit')
    # preview of every program of the 8850 map on part A, and with SHIFT (the phrase)
    s.midi(bytes([0xB0, 0, 0])); s.midi(bytes([0xB0, 32, 4]))
    for pc in range(128):
        s.midi(bytes([0xC0, pc])); s.wait(0.05); press(s, 'PreviewPush', hold=0.6, after=0.1)
        press(s, 'Shift', 'PreviewPush', hold=0.1, after=4.0); press(s, 'PreviewPush', hold=0.05, after=0.2)
    # drum preview
    press(s, 'Drum'); press(s, 'PreviewPush', hold=0.5); press(s, 'Shift', 'PreviewPush', after=4.0); press(s, 'PreviewPush'); press(s, 'Exit')
    # menu walk: every top button, every F page, value changes, encoder push
    for top in ('Edit', 'Effects', 'Drum', 'Instrument', 'InstMap', 'Variation', 'Solo', 'Mute', 'PartLeft', 'PartRight'):
        for shift in (False, True):
            press(s, *(('Shift', top) if shift else (top,)))
            for f in ('F1', 'F2', 'F3', 'F4', 'F4', 'F4'):
                press(s, f)
                for _ in range(6):
                    s.lines.append('encoder 1'); s.wait(0.05); s.lines.append('encoder -1'); s.wait(0.05)
                    press(s, 'Inc', after=0.05); press(s, 'Dec', after=0.05)
                    s.lines.append('encoder 3'); s.wait(0.05)
                press(s, 'ValuePush'); press(s, 'Enter'); press(s, 'Exit')
            press(s, 'Exit'); press(s, 'Exit')
    return s
def note(s, ch, k, v, h=0.04, t=0.01):
    s.midi(sx([0x90|ch, k, v])); s.wait(h); s.midi(sx([0x80|ch, k, 0])); s.wait(t)
def tones(lsb):
    s = base()
    for e in MAPS[lsb]:
        s.midi(sx([0xB0, 0, e['msb']])); s.midi(sx([0xB0, 32, int(lsb)])); s.midi(sx([0xC0, e['program']-1])); s.wait(0.01)
        note(s, 0, 60, 100); note(s, 0, 36, 30, 0.02); note(s, 0, 96, 127, 0.02)
    return s
def allsel():
    s = base()
    for lsb in range(0, 5):
        for msb in range(128):
            s.midi(sx([0xB0, 0, msb])); s.midi(sx([0xB0, 32, lsb]))
            for pc in range(128): s.midi(sx([0xC0, pc])); s.wait(0.002)
    # LSB 119 / GM2 / user banks
    for lsb, msb in ((119, 0), (0, 120), (0, 121), (0, 64), (0, 65)):
        s.midi(sx([0xB0, 0, msb])); s.midi(sx([0xB0, 32, lsb]))
        for pc in range(128): s.midi(sx([0xC0, pc])); s.wait(0.002); note(s, 0, 60, 100, 0.01, 0.002)
    return s
def drums(lsbs):
    s = base()
    for lsb in lsbs:
        for kit in KITS[lsb]:
            s.midi(sx([0xB9, 0, 0])); s.midi(sx([0xB9, 32, int(lsb)])); s.midi(sx([0xC9, kit['program']-1])); s.wait(0.02)
            for k in range(128): note(s, 9, k, 100, 0.02, 0.004)
    return s
def effects():
    s = base()
    s.midi(sx([0xC0, 0]))
    for e in EFX:
        t = int(e['type'], 16)
        s.midi(gs([0x40, 0x03, 0x00], [t >> 8, t & 0xff])); s.midi(gs([0x40, 0x41, 0x22], [1])); s.wait(0.05)
        for p in range(20): s.midi(gs([0x40, 0x03, 0x03+p], [0x7f])); s.midi(gs([0x40, 0x03, 0x03+p], [0x00])); s.midi(gs([0x40, 0x03, 0x03+p], [0x40]))
        s.midi(gs([0x40, 0x03, 0x1b], [0x11])); s.midi(gs([0x40, 0x03, 0x1c], [0x7f]))
        s.midi(sx([0xB0, 0x11, 100])); note(s, 0, 60, 100, 0.15, 0.1)
    for m in range(8):
        s.midi(gs([0x40, 1, 0x30], [m])); s.midi(gs([0x40, 1, 0x33], [100])); note(s, 0, 60, 100, 0.1, 0.1)
        s.midi(gs([0x40, 1, 0x38], [m])); s.midi(gs([0x40, 1, 0x3a], [100])); note(s, 0, 60, 100, 0.1, 0.1)
    for m in range(10):
        s.midi(gs([0x40, 1, 0x50], [m])); s.midi(gs([0x40, 1, 0x58], [100])); note(s, 0, 60, 100, 0.1, 0.1)
    for a, v in ((0x31, 7), (0x32, 7), (0x34, 127), (0x35, 127), (0x37, 127), (0x39, 7), (0x3b, 127), (0x3c, 127), (0x3d, 127), (0x3e, 127), (0x3f, 127), (0x40, 127), (0x51, 7), (0x52, 0x73), (0x59, 0x7f), (0x5a, 0x7f)):
        s.midi(gs([0x40, 1, a], [v])); note(s, 0, 60, 100, 0.05, 0.05)
    for a in range(0x200, 0x204): s.midi(gs([0x40, a >> 8, a & 0xff], [0x4c if a & 1 else 1]))
    note(s, 0, 60, 100, 0.1, 0.1)
    return s
def params():
    s = base()
    for p in PIDS:
        a = p['address']
        for part in ('0', '5', 'A') if 'x' in a.lower() else ('',):
            ad = int(a.lower().replace('x', part.lower()), 16) if part else int(a, 16)
            if ad in (0x7f, 0x40007f): continue
            for v in (0x00, 0x40, 0x7f):
                s.midi(gs([ad >> 16, (ad >> 8) & 0xff, ad & 0xff], [v] * p['size']))
            s.wait(0.003)
        s.wait(0.002)
    note(s, 0, 60, 100); note(s, 9, 38, 100)
    # data requests (RQ1) for every parameter
    for p in PIDS[::3]:
        ad = int(p['address'].lower().replace('x', '0'), 16)
        b = [ad >> 16, (ad >> 8) & 0xff, ad & 0xff, 0, 0, p['size']]
        s.midi(bytes([0xF0, 0x41, 0x10, 0x42, 0x11] + b + [(128 - sum(b) % 128) % 128, 0xF7])); s.wait(0.01)
    return s
def controllers():
    s = base()
    for ch in (0, 9):
        for cc in range(0, 120):
            for v in (127, 0, 64):
                s.midi(sx([0xB0|ch, cc, v]))
            note(s, ch, 60, 100, 0.01, 0.002)
        for r in range(0, 6):
            s.midi(sx([0xB0|ch, 101, 0])); s.midi(sx([0xB0|ch, 100, r])); s.midi(sx([0xB0|ch, 6, 70])); s.midi(sx([0xB0|ch, 38, 10])); s.midi(sx([0xB0|ch, 96, 0])); s.midi(sx([0xB0|ch, 97, 0])); note(s, ch, 60, 100, 0.02)
        for msb in (1, 0x14, 0x15, 0x16, 0x18, 0x1a, 0x1c, 0x1d, 0x1e, 0x24, 0x7f):
            for lsb in range(0, 128, 1 if msb in (1,) else 9):
                s.midi(sx([0xB0|ch, 99, msb])); s.midi(sx([0xB0|ch, 98, lsb])); s.midi(sx([0xB0|ch, 6, 90]))
            note(s, ch, 60, 100, 0.02)
        s.midi(sx([0xE0|ch, 0, 127])); s.midi(sx([0xD0|ch, 127])); s.midi(sx([0x90|ch, 60, 100])); s.midi(sx([0xA0|ch, 60, 127])); s.wait(0.05); s.midi(sx([0x80|ch, 60, 64])); s.midi(sx([0xE0|ch, 0, 64]))
        for cc in (120, 121, 123, 124, 125, 126, 127): s.midi(sx([0xB0|ch, cc, 0])); s.wait(0.01)
    # polyphony overflow, mono, legato, portamento
    s.midi(sx([0xB0, 65, 127])); s.midi(sx([0xB0, 5, 40])); s.midi(sx([0xB0, 126, 1]))
    for k in range(40, 80): s.midi(sx([0x90, k, 100])); s.wait(0.01)
    for k in range(40, 80): s.midi(sx([0x80, k, 0]))
    s.midi(sx([0xB0, 127, 0]))
    for ch in range(16):
        for k in range(48, 72): s.midi(sx([0x90|ch, k, 100]))
    s.wait(0.3)
    for ch in range(16): s.midi(sx([0xB0|ch, 123, 0]))
    s.wait(0.5)
    return s
def modes():
    s = base()
    seqs = {
        'gm1': [0xF0, 0x7E, 0x7F, 0x09, 0x01, 0xF7], 'gm2': [0xF0, 0x7E, 0x7F, 0x09, 0x03, 0xF7], 'gmoff': [0xF0, 0x7E, 0x7F, 0x09, 0x02, 0xF7],
        'xg': [0xF0, 0x43, 0x10, 0x4C, 0x00, 0x00, 0x7E, 0x00, 0xF7], 'gs': list(gs([0x40, 0, 0x7f], [0])),
        'single': list(gs([0, 0, 0x7f], [0])), 'double': list(gs([0, 0, 0x7f], [1])),
        'mvol': [0xF0, 0x7F, 0x7F, 0x04, 0x01, 0, 0x60, 0xF7], 'mtune': [0xF0, 0x7F, 0x7F, 0x04, 0x03, 0, 0x50, 0xF7],
        'idreq': [0xF0, 0x7E, 0x7F, 0x06, 0x01, 0xF7],
    }
    for name in ('gm1', 'gm2', 'xg', 'double', 'gs', 'single', 'gmoff', 'mvol', 'mtune', 'idreq'):
        s.midi(bytes(seqs[name])); s.wait(0.5)
        for msb, lsb in ((0, 0), (0, 1), (0, 2), (8, 0), (64, 0), (126, 0), (127, 0), (120, 0), (121, 1)):
            s.midi(sx([0xB0, 0, msb])); s.midi(sx([0xB0, 32, lsb]))
            for pc in range(0, 128, 7): s.midi(sx([0xC0, pc])); note(s, 0, 60, 100, 0.02, 0.005)
            s.midi(sx([0xB9, 0, msb])); s.midi(sx([0xB9, 32, lsb]))
            for pc in range(0, 128, 8): s.midi(sx([0xC9, pc])); note(s, 9, 38, 100, 0.02, 0.005)
        # XG parameter changes in XG mode
        for a in ((0, 0, 0), (2, 1, 0), (2, 1, 0x20), (2, 1, 0x40), (8, 0, 1), (8, 0, 7), (8, 0, 0x18), (0x30, 0, 0), (0x31, 0, 0)):
            s.midi(bytes([0xF0, 0x43, 0x10, 0x4C, *a, 0x40, 0xF7])); s.wait(0.01)
        s.midi(bytes([0xF0, 0x41, 0x10, 0x42, 0x12, 0x10, 0x00, 0x00, 0x00, 0x70, 0xF7]))   # bad checksum
        s.midi(bytes([0xF0, 0x41, 0x10, 0x45, 0x12, 0x10, 0x00, 0x00, 0x41, 0x42, 0x43, 0x6a, 0xF7]))   # SC-55 LCD text
        s.midi(bytes([0xF0, 0x41, 0x10, 0x45, 0x12, 0x10, 0x01, 0x00] + [0x1f] * 64 + [0x00, 0xF7]))   # LCD bitmap
        s.midi(bytes([0xF0, 0x41, 0x10, 0x16, 0x12, 0x10, 0x00, 0x00, 0x00, 0x70, 0xF7]))   # MT-32 style
    return s
def run(job):
    name, s = job
    s.lines += ['readtrace 0', 'codetrace 0']
    tr = os.path.join(OUT, name + '.trace')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, tr], input='\n'.join(s.lines) + '\n', text=True, check=True, capture_output=True,
                   env=dict(os.environ, XPTRACE_COVER='1'))
    return name
OUT = sys.argv[1]
if __name__ == '__main__':
    from concurrent.futures import ThreadPoolExecutor
    jobs = [('tones' + l, tones(l)) for l in ('1', '2', '3', '4')] + [('allsel', allsel()), ('drums12', drums(['1', '2'])), ('drums34', drums(['3', '4'])),
            ('effects', effects()), ('params', params()), ('controllers', controllers()), ('modes', modes()), ('idle', base()), ('panel', panel())]
    with ThreadPoolExecutor(8) as ex:
        for n in ex.map(run, jobs): print('done', n, flush=True)
