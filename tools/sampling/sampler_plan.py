#!/usr/bin/env python3
"""Builds a tone-sampling plan (JSON) for `I2SCapture --sample-tones` from a
Domino instrument definition (e.g. local/instruments/SC-8850.domino.xml).

    tools/sampling/sampler_plan.py DEF.xml --map 8850Map --capital --drums 1 -o plan.json

--capital      only the capital tones (MSB 0) of the map
--msb 0,8,16   only these bank MSBs
--programs     1-based program range, e.g. 1-8
--drums        drum set programs (1-based, comma separated; "all" for every set)
--no-tones     drum sets only
--keys         melodic keys, "24-96" (default) or a list "36,48,60"
--vels         velocities (default 32,64,96,127)
--auto         find each tone's velocity layers and key zones with short notes, then record
               one note per zone and layer (--keys is then the scanned range, default 21-108)
"""
import os
import argparse
import json
import re
import sys
import xml.etree.ElementTree as ET


def load(path):
    raw = open(path, 'rb').read()
    m = re.search(rb'encoding="([^"]+)"', raw[:200])
    enc = m.group(1).decode() if m else 'utf-8'
    text = raw.decode(enc, errors='replace')
    text = re.sub(r'<\?xml[^>]*\?>', '', text, count=1)
    return ET.fromstring(text)


def ranges(spec):
    out = []
    for part in spec.split(','):
        if '-' in part:
            a, b = part.split('-')
            out += range(int(a), int(b) + 1)
        elif part:
            out.append(int(part))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('definition')
    ap.add_argument('--map', default='8850Map')
    ap.add_argument('--capital', action='store_true')
    ap.add_argument('--msb')
    ap.add_argument('--programs')
    ap.add_argument('--drums', default='')
    ap.add_argument('--no-tones', action='store_true')
    ap.add_argument('--keys')
    ap.add_argument('--auto', action='store_true')
    ap.add_argument('--vels', default='32,64,96,127')
    ap.add_argument('--hold', type=float, help='melodic note length (s; default 2.5, auto 4)')
    ap.add_argument('--release', type=float, help='max wait after note-off (s; default 3, auto 4)')
    ap.add_argument('--drum-hold', type=float, default=0.3)
    ap.add_argument('--drum-release', type=float, default=8.0)
    ap.add_argument('-o', '--output', required=True)
    a = ap.parse_args()

    root = load(a.definition)
    keys, vels = ranges(a.keys or ('21-108' if a.auto else '24-96')), ranges(a.vels)
    a.hold = a.hold or (4.0 if a.auto else 2.5)
    a.release = a.release or (4.0 if a.auto else 3.0)
    mode = 'auto' if a.auto else 'full'
    msbs = set(ranges(a.msb)) if a.msb else ({0} if a.capital else None)
    progs = set(ranges(a.programs)) if a.programs else None
    tones = []

    if not a.no_tones:
        m = next((m for m in root.find('InstrumentList').findall('Map') if m.get('Name') == a.map), None)
        if m is None:
            sys.exit(f'map {a.map} not found')
        for pc in m.findall('PC'):
            p = int(pc.get('PC'))
            if progs and p not in progs:
                continue
            for b in pc.findall('Bank'):
                msb, lsb = int(b.get('MSB')), int(b.get('LSB'))
                if msbs is not None and msb not in msbs:
                    continue
                tones.append({
                    'id': f'{a.map}/{msb:03d}-{lsb:03d}-{p:03d}',
                    'name': b.get('Name'), 'msb': msb, 'lsb': lsb, 'program': p - 1,
                    'drum': False, 'mode': mode, 'keys': keys, 'velocities': vels,
                    'hold': a.hold, 'release': a.release,
                })

    if a.drums:
        m = next((m for m in root.find('DrumSetList').findall('Map') if m.get('Name') == a.map), None)
        if m is None:
            sys.exit(f'drum map {a.map} not found')
        want = None if a.drums == 'all' else set(ranges(a.drums))
        for pc in m.findall('PC'):
            p = int(pc.get('PC'))
            if want and p not in want:
                continue
            for b in pc.findall('Bank'):
                msb, lsb = int(b.get('MSB')), int(b.get('LSB'))
                names = {int(t.get('Key')): t.get('Name') for t in b.findall('Tone')}
                tones.append({
                    'id': f'{a.map}/drum-{msb:03d}-{lsb:03d}-{p:03d}',
                    'name': b.get('Name'), 'msb': msb, 'lsb': lsb, 'program': p - 1,
                    'drum': True, 'mode': mode, 'keys': sorted(names), 'keyNames': {str(k): v for k, v in names.items()},
                    'velocities': vels, 'hold': a.drum_hold, 'release': a.drum_release,
                })

    here = os.path.dirname(os.path.abspath(__file__))
    plan = {'format': 1, 'map': a.map, 'tones': tones}
    if a.auto:
        plan['analyzer'] = [os.path.join(os.path.dirname(os.path.dirname(here)), 'local', 'venv', 'bin', 'python'),
                            os.path.join(here, 'tone_zones.py')]
        plan['velocityKey'] = 60
        # guess: 2 layers, 12 zones; short notes ~0.55 s, long ones hold + half the release cap
        long_note = a.hold + a.release * 0.5 + 0.3
        secs = sum(60 * 0.55 + 12 * 0.55 * 2 + 2 * len(t['keys']) * 0.55 + 24 * long_note if not t['drum']
                   else len(t['keys']) * (12 * 0.55 + 1.5 * (a.drum_hold + a.drum_release * 0.4 + 0.3)) for t in tones)
        notes = None
    else:
        notes = sum(len(t['keys']) * len(t['velocities']) for t in tones)
        secs = sum(len(t['keys']) * len(t['velocities']) * (t['hold'] + t['release'] * 0.5 + 0.3) for t in tones)
    json.dump(plan, open(a.output, 'w'), ensure_ascii=False, indent=1)
    print(f'{len(tones)} tones, {"auto" if notes is None else f"{notes} notes"}, about {secs / 3600:.1f} h -> {a.output}')


if __name__ == '__main__':
    main()
