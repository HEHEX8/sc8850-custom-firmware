#!/usr/bin/env python3
"""Reads the SC-8850 data ROM (the 2 MiB one, R01561945 / sc8850_data.bin): tones, their
partials, the multisamples (key zones) and samples those use.

    local/venv/bin/python tools/rom/sc8850_rom.py DATA.bin --tone "Piano 1"
    local/venv/bin/python tools/rom/sc8850_rom.py DATA.bin --map local/instruments/SC-8850.domino.xml -o local/rom/8850map.json

Layout (worked out against the module; offsets in the data ROM):
- 0x100: tone records, 256 bytes each: name (12), common parameters, then two partials of
  0x6e bytes at +0x24 and +0x92. Partial +2: multisample number (u16 BE, FFFF = unused);
  +0x4f: velocity range as four values: lower, end of the lower fade, start of the upper fade,
  upper (a trapezoid; 80 80 127 127 = from 80 up, no fade)
- 0xfc4ce: record numbers of tones spanning two records (four partials), u16 BE, FFFF-terminated.
  The firmware never reads this list or those records: it is the older form of the 4-partial
  tones (0xfc4ce = first records, 0xfc5ce = second records, 128 slots each); the firmware plays
  the 4-partial records at 0xa5100 instead, whose first 122 match these pairs byte for byte
- 0xb4500: multisamples, 0x8c bytes each: name (12), upper key of each zone (32, ascending,
  last 127), sample number per zone (u16 BE x 32), a value per zone (32)
- 0x10a84e: drum kits, 0x50c bytes each, laid out as the firmware's RAM copy (0x4d79c): the
  instrument (tone record, u16 BE, FFFF = none) of each of the 128 keys, then eight per-key
  parameters of 128 bytes each, then the name (12) (an earlier reading took the name as the start
  of the record, which paired each name with the next kit's keys):
  level, pitch (60 = as is), exclusive group, pan, reverb, chorus, delay sends, Rx switches (bit 4
  note-on, bit 0 note-off: 0x11 = the key stops at note-off, e.g. Snare Roll). 88 kits:
  the 8850 map's 38 first, then the older maps' and GM2's
- right after them: samples, 22 bytes each: flags and start address (4), ?, original key (+6),
  loop start (3, +7), end (4, +10), ...
Tone numbers follow the 8850 map's order (program, then bank MSB) once the extra records (the L
halves of some stereo tones, tones of the other maps) are skipped; --map aligns them by name.
"""
import argparse
import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
import difflib

TONES, TONE_SIZE, TONE_COUNT = 0x100, 256, 2641
PARTIALS = (0x24, 0x92)
PAIR_LIST = 0xfc4ce
MS_TABLE, MS_SIZE = 0xb4500, 0x8c
SMP_SIZE = 22
KITS, KIT_SIZE, KIT_COUNT = 0x10a84e, 0x50c, 88
KIT_PARAMS = ('level', 'pitch', 'group', 'pan', 'reverb', 'chorus', 'delay', 'rx')


class Rom:
    def __init__(self, path):
        self.d = open(path, 'rb').read()
        d = self.d
        self.names = [d[TONES + i * TONE_SIZE:TONES + i * TONE_SIZE + 12].decode('ascii', 'replace').rstrip()
                      for i in range(TONE_COUNT)]
        pairs, o = [], PAIR_LIST
        while struct.unpack('>H', d[o:o + 2])[0] != 0xffff:
            pairs.append(struct.unpack('>H', d[o:o + 2])[0])
            o += 2
        self.pairs = set(pairs)
        # multisample table: records while the zone keys stay a valid ascending list
        self.ms_count = 0
        while True:
            o = MS_TABLE + self.ms_count * MS_SIZE
            keys = list(d[o + 12:o + 44])
            if not all(32 <= c < 127 for c in d[o:o + 12]) or keys[-1] != 127 or keys != sorted(keys):
                break
            self.ms_count += 1
        self.samples_at = MS_TABLE + self.ms_count * MS_SIZE
        self.sample_count = (PAIR_LIST - self.samples_at) // SMP_SIZE
        # tones: one record, or two for the four-partial tones
        self.tones, i = [], 0
        while i < TONE_COUNT:
            n = 2 if i in self.pairs else 1
            self.tones.append((i, n))
            i += n

    def multisample(self, n):
        d, o = self.d, MS_TABLE + n * MS_SIZE
        keys = list(d[o + 12:o + 44])
        count = keys.index(127) + 1
        smp = struct.unpack('>32H', d[o + 44:o + 108])[:count]
        zones, lo = [], 0
        for hi, s in zip(keys[:count], smp):
            zones.append({'lo': lo, 'hi': hi, 'sample': s,
                          'root': self.sample(s)['root'] if s < self.sample_count else None})
            lo = hi + 1
        return {'number': n, 'name': d[o:o + 12].decode('ascii', 'replace').rstrip(), 'zones': zones}

    def sample(self, n):
        r = self.d[self.samples_at + n * SMP_SIZE:self.samples_at + (n + 1) * SMP_SIZE]
        return {'number': n, 'root': r[6], 'start': struct.unpack('>I', bytes([r[0] & 0x0f]) + r[1:4])[0],
                'flags': r[0] >> 4, 'loop': struct.unpack('>I', b'\0' + r[7:10])[0],
                'end': struct.unpack('>I', r[10:14])[0]}

    def kit(self, k):
        d, o = self.d, KITS + k * KIT_SIZE
        refs = struct.unpack('>128H', d[o:o + 256])
        params = [d[o + 256 + p * 128:o + 256 + (p + 1) * 128] for p in range(len(KIT_PARAMS))]
        rec2tone = {rec: t for t, (rec, n) in enumerate(self.tones)}
        keys = []
        for key, r in enumerate(refs):
            if r == 0xffff:
                continue
            e = {'key': key, 'record': r, 'instrument': self.names[r]} | {n: params[i][key] for i, n in enumerate(KIT_PARAMS)}
            e['tone'] = rec2tone.get(r)
            keys.append(e)
        return {'number': k, 'name': d[o + 0x500:o + 0x50c].decode('ascii', 'replace').rstrip(), 'keys': keys}

    def partials(self, record, count):
        out = []
        for rec in range(record, record + count):
            r = self.d[TONES + rec * TONE_SIZE:TONES + (rec + 1) * TONE_SIZE]
            for b in PARTIALS:
                ms = struct.unpack('>H', r[b + 2:b + 4])[0]
                if ms == 0xffff:
                    continue
                out.append({'record': rec, 'multisample': ms, 'velocity': list(r[b + 0x4f:b + 0x53])})
        return out

    def tone(self, t):
        rec, n = self.tones[t]
        parts = self.partials(rec, n)
        for p in parts:
            m = self.multisample(p['multisample'])
            p['msName'] = m['name']
            p['zones'] = m['zones']
        return {'record': rec, 'records': n, 'name': self.names[rec], 'partials': parts}


def norm(s):
    return re.sub(r'[^a-z0-9]', '', s.lower())


def domino_map(path, name):
    raw = open(path, 'rb').read()
    m = re.search(rb'encoding="([^"]+)"', raw[:200])
    text = re.sub(r'<\?xml[^>]*\?>', '', raw.decode(m.group(1).decode() if m else 'utf-8', 'replace'), count=1)
    root = ET.fromstring(text)
    mp = [x for x in root.find('InstrumentList').findall('Map') if x.get('Name') == name][0]
    return [(int(pc.get('PC')) - 1, int(b.get('MSB')), int(b.get('LSB')), b.get('Name'))
            for pc in mp.findall('PC') for b in pc.findall('Bank')]


def align_8850(rom, domino):
    """ROM tone number for each map entry, by name (a few spellings differ, extra records skip)."""
    a = [norm(x[3]) for x in domino]
    b = [norm(rom.names[r]) for r, _ in rom.tones]
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    match = {}
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == 'equal' or (tag == 'replace' and i2 - i1 == j2 - j1):
            for k in range(i2 - i1):
                match[i1 + k] = j1 + k
    return match


def velocity_span(v):
    """A partial's velocity range (a, b, c, d): it fades in between a and b and out between c
    and d (either order), so it sounds from min(a, b) to max(c, d) and at full level from
    max(a, b) to min(c, d). Piano 1's soft half, 0 10 79 79, fades in up to 10; Cabasa's two
    halves, 0 0 99 127 and 100 70 127 127, crossfade between 70 and 127."""
    a, b, c, d = v
    return min(a, b), max(a, b), min(c, d), max(c, d)


def summarize(t):
    """Where the set of sounding partials changes along velocity (layer boundaries), the
    crossfade regions, and the key-zone boundaries across a tone's partials."""
    spans = [velocity_span(p['velocity']) for p in t['partials']]
    # a partial present at velocity v (level may be fading)
    sets = [frozenset(i for i, (lo, _, _, hi) in enumerate(spans) if lo <= v <= hi) for v in range(1, 128)]
    splits = [v for v in range(2, 128) if sets[v - 1] != sets[v - 2]]
    fades = sorted({(lo, full) for lo, full, _, _ in spans if full > lo and lo > 0} |
                   {(full2, hi) for _, _, full2, hi in spans if hi > full2 and hi < 127} |
                   {(lo, full) for lo, full, _, _ in spans if full > lo and lo == 0 and full > 1})
    keys = sorted({z['lo'] for p in t['partials'] for z in p['zones']} - {0})
    return {'velocitySplits': splits, 'velocityFades': [list(f) for f in fades], 'zoneStarts': keys}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('rom')
    ap.add_argument('--tone', help='show tones with this name')
    ap.add_argument('--map', help='Domino definition: tabulate the 8850 map')
    ap.add_argument('-o', '--output')
    ap.add_argument('--kits', help='write every drum kit with its instruments to this JSON')
    a = ap.parse_args()
    rom = Rom(a.rom)
    print(f'{len(rom.tones)} tones in {TONE_COUNT} records, {rom.ms_count} multisamples', file=sys.stderr)
    if a.tone:
        for t in range(len(rom.tones)):
            if rom.names[rom.tones[t][0]] == a.tone:
                tone = rom.tone(t)
                print(json.dumps(tone | summarize(tone), indent=1))
    if a.map:
        dom = domino_map(a.map, '8850Map')
        match = align_8850(rom, dom)
        out = []
        for k, (pc, msb, lsb, name) in enumerate(dom):
            if k not in match:
                continue
            t = rom.tone(match[k])
            out.append({'program': pc, 'msb': msb, 'lsb': lsb, 'name': name, 'romTone': match[k]} | t | summarize(t))
        print(f'{len(out)} of {len(dom)} tones mapped', file=sys.stderr)
        if a.output:
            json.dump(out, open(a.output, 'w'), indent=1)
    if a.kits:
        kits = [rom.kit(k) for k in range(KIT_COUNT)]
        insts = {}
        for kit in kits:
            for e in kit['keys']:
                if e['tone'] is not None and e['tone'] not in insts:
                    t = rom.tone(e['tone'])
                    insts[e['tone']] = t | summarize(t)
        json.dump({'kits': kits, 'instruments': insts}, open(a.kits, 'w'), indent=1)
        print(f'{len(kits)} kits, {len(insts)} instruments', file=sys.stderr)


if __name__ == '__main__':
    main()
