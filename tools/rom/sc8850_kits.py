#!/usr/bin/env python3
"""The SC-8850's drum kits as the firmware sets them up: for every program of a map on the drum
part, the kit the firmware copies into work RAM (key -> tone record, level, pitch, group, pan,
reverb, chorus, delay, flags). Read from the running firmware's RAM (88lib), not from audio.

    local/venv/bin/python tools/rom/sc8850_kits.py --lsb 4 > local/definitions/kits_8850map.json
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
import toolpath  # noqa: E402,F401
import xp_probe as X  # noqa: E402

KIT_RAM = 0x4d79c             # drum setup of part A10: refs u16 x128, then 8 x 128 bytes, then the name
ARRAYS = ('level', 'pitch', 'group', 'pan', 'reverb', 'chorus', 'delay', 'flags')


def dump(msb, lsb, program):
    tmp = tempfile.mkdtemp()
    s = X.Script()
    s.reset()
    s.midi(bytes([0xB9, 0, msb]))
    s.midi(bytes([0xB9, 32, lsb]))
    s.midi(bytes([0xC9, program]))
    s.wait(0.1)
    s.lines.append(f'dumpram {tmp}/ram.bin')
    subprocess.run([X.DRIVER, X.ROMS, X.WAVE, os.path.join(tmp, 't')], input='\n'.join(s.lines) + '\n', text=True,
                   check=True, capture_output=True)
    ram = open(os.path.join(tmp, 'ram.bin'), 'rb').read()
    k = ram[KIT_RAM:KIT_RAM + 0x50c]
    refs = [int.from_bytes(k[i * 2:i * 2 + 2], 'big') for i in range(128)]
    arr = {n: list(k[0x100 + i * 128:0x100 + (i + 1) * 128]) for i, n in enumerate(ARRAYS)}
    return {'program': program, 'name': k[0x500:0x50c].decode('ascii', 'replace').rstrip(), 'refs': refs} | arr


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--msb', type=int, default=0)
    ap.add_argument('--lsb', type=int, default=4)
    a = ap.parse_args()
    with ThreadPoolExecutor(8) as ex:
        kits = list(ex.map(lambda p: dump(a.msb, a.lsb, p), range(128)))
    # a program the map has no kit for leaves the previous (default) kit: keep distinct ones
    out, seen = [], {}
    for k in kits:
        sig = json.dumps(k['refs']) + k['name']
        if sig in seen and k['program'] != 0:
            continue
        seen[sig] = k['program']
        out.append(k)
    json.dump(out, sys.stdout)
    print(f'{len(out)} kits: ' + ', '.join(f"{k['program']}:{k['name']}" for k in out), file=sys.stderr)


if __name__ == '__main__':
    main()
